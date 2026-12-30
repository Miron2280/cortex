"""Index-local observations. A spelling match is a lead, never a business decision."""

import json
import re
from hashlib import sha256

from cortex.index import graph
from cortex.universal.store import decode, redact, valid

SCHEMA = """
CREATE TABLE IF NOT EXISTS biz_source(
 project TEXT, path TEXT, name TEXT, label TEXT, line INTEGER, provider TEXT,
 expression TEXT, shape TEXT, PRIMARY KEY(project,path,name,line,provider));
CREATE INDEX IF NOT EXISTS biz_lookup ON biz_source(project,label);
CREATE TABLE IF NOT EXISTS biz_index(project TEXT, path TEXT, oid TEXT NOT NULL, PRIMARY KEY(project,path));
CREATE VIEW IF NOT EXISTS biz_active AS
 SELECT s.*,f.oid,a.version FROM biz_source s
 JOIN biz_index b ON b.project=s.project AND b.path=s.path
 JOIN files f ON f.project=b.project AND f.path=b.path AND f.oid=b.oid
 JOIN cx_analysis a ON a.fid=f.rowid;
CREATE TABLE IF NOT EXISTS biz_gap(project TEXT, path TEXT, issue TEXT, PRIMARY KEY(project,path));
CREATE TABLE IF NOT EXISTS biz_trace(
 id INTEGER PRIMARY KEY, project TEXT, sha TEXT, path TEXT, label TEXT, kind TEXT, evidence TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS biz_traces ON biz_trace(project,label,id);
CREATE TABLE IF NOT EXISTS biz_log(
 project TEXT, concept TEXT, scope TEXT, version INTEGER, sha TEXT, kind TEXT, body TEXT,
 created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(project,concept,scope,version));
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(pack(value).encode()).hexdigest()


def safe(value, limit=120):
    return (
        valid(value)
        and len(value) <= limit
        and value.strip() == value
        and not re.search(
            r"(?i)passwd|password|credential|secret|token|пароль|токен|authorization|cookie|api[_-]?key|private[_-]?key|[<>`]",
            value,
        )
    )


def identifier(value):
    return safe(value, 80) and value.isidentifier()


def label(value):
    require(identifier(value), "Use a safe metric identifier")
    return value.casefold()


def text(value, limit=180):
    require(safe(value, limit), "Provide short, non-sensitive business metadata")
    return value


def _discover(path, raw):
    from cortex.business.groups import compile_formula
    from cortex.universal.worker import discover_masked

    if raw is None:
        return [], ""
    if len(raw) > 512_000:
        return [], "size_limit"
    source, encoding = decode(raw)
    if encoding == "binary" or "\0" in source or re.search("[\x01-\x08\x0e-\x1f]", source):
        return [], "binary"
    masked = "\n".join(redact(source))
    if not any(t in masked for t in ("+", "-", "*", "/", "(", "@metric")):
        return [], ""
    found, issues = discover_masked(path, masked)
    rows = {}
    gap = "partial_discovery" if set(issues) - {"aggregate"} or len(found) > 64 else ""
    if "parse_failed" in issues:
        return [], "parse_failed"
    for item in found[:64]:
        name, line, provider, expr = (item[k] for k in ("name", "line", "provider", "expression"))
        if not (
            identifier(name)
            and type(line) is int
            and line >= 1
            and safe(provider, 40)
            and safe(expr, 350)
            and "[скрыто]" not in expr
        ):
            gap = "filtered"
            continue
        try:
            parsed = compile_formula(expr)
        except ValueError:
            # Never keep arbitrary snippets on parser failure, only their location and digest.
            expression, shape = "", "unsupported:" + digest(expr)
        else:
            expression, shape = parsed["expression"], digest(parsed["shape"])
        key = (name, line, provider)
        if key in rows:
            expression, shape, gap = "", "ambiguous", "ambiguous"
        rows[key] = (name, label(name), line, provider, expression, shape)
    return sorted(rows.values()), "incomplete" if "incomplete" in issues or len(found) > 64 else gap


def replace(db, project, sha, path, raw, *, oid=None, history=True):
    """Called in the same transaction as the file index. An overlay never writes history."""
    key = project, path
    db.execute("DELETE FROM biz_index WHERE project=? AND path=?", key)
    if raw is not None:
        require(bool(oid), "Expected a source revision")
        db.execute("INSERT INTO biz_index VALUES(?,?,?)", (*key, oid))
    if not safe(path, 300):
        return
    previous = [
        tuple(row)
        for row in db.execute(
            "SELECT name,label,line,provider,expression,shape FROM biz_source WHERE project=? AND path=? ORDER BY name,label,line,provider",
            key,
        )
    ]
    try:
        current, gap = _discover(path, raw)
    except (ValueError, ArithmeticError, RecursionError, SyntaxError, UnicodeError, OSError):
        current, gap = [], "parse_failed"
    db.execute("DELETE FROM biz_gap WHERE project=? AND path=?", key)
    if gap:
        db.execute("INSERT INTO biz_gap VALUES(?,?,?)", (*key, gap))
    if gap == "parse_failed":
        # Do not mistake a failed read for removal. No live stamp -> retry even on the same SHA.
        db.execute("DELETE FROM biz_index WHERE project=? AND path=?", key)
        return
    if previous == current:
        return
    db.execute("DELETE FROM biz_source WHERE project=? AND path=?", key)
    db.executemany("INSERT INTO biz_source VALUES(?,?,?,?,?,?,?,?)", [(*key, *row) for row in current])
    if history:
        for kind, delta in [
            ("removed", set(previous) - set(current)),
            ("observed", set(current) - set(previous)),
        ]:
            for name, norm, line, provider, expression, shape in sorted(delta):
                evidence = dict(name=name, line=line, provider=provider, expression=expression, shape=shape)
                db.execute(
                    "INSERT INTO biz_trace(project,sha,path,label,kind,evidence) VALUES(?,?,?,?,?,?)",
                    (project, sha, path, norm, kind, pack(evidence)),
                )


def remove_orphans(db, project, sha):
    # A previous release can remove files in a shared database without knowing about this catalog.
    paths = db.execute(
        """SELECT path FROM biz_index WHERE project=?
                         UNION SELECT path FROM biz_gap WHERE project=?
                         UNION SELECT path FROM biz_source WHERE project=?
                         EXCEPT SELECT path FROM files WHERE project=?""",
        (project,) * 4,
    ).fetchall()
    for (path,) in paths:
        replace(db, project, sha, path, None)


def page(offset):
    require(type(offset) is int and 0 <= offset <= 10_000_000, "Invalid offset")


def candidates(db, p, concept="", path="", offset=0):
    page(offset)
    args = [p["name"], graph.VERSION]
    where = "project=? AND version=?"
    if concept != "":
        where += " AND label=?"
        args.append(label(concept))
    if path != "":
        where += " AND path=?"
        args.append(text(path, 300))
    rows = db.execute(
        "SELECT path,name,line,provider,expression FROM biz_active WHERE "
        + where
        + " ORDER BY label,path,line,name,provider LIMIT 13 OFFSET ?",
        (*args, offset),
    ).fetchall()
    gaps = db.execute(
        "SELECT count(*) FROM biz_gap WHERE project=?" + (" AND path=?" if path else ""),
        (p["name"], path) if path else (p["name"],),
    ).fetchone()[0]
    return dict(
        candidates=[
            dict(**dict(r), status="OBSERVED" if r["expression"] else "INCOMPLETE") for r in rows[:12]
        ],
        next_offset=offset + 12 if len(rows) > 12 else None,
        files_with_gaps=gaps,
        basis="Indexed hints, not approved definitions. Blank expressions are not executable.",
    )


def timeline(db, p, concept, scope="", offset=0):
    page(offset)
    key = label(concept)
    if scope:
        rows = db.execute(
            "SELECT version,sha,kind,created,body FROM biz_log WHERE project=? AND concept=? AND scope=? "
            "ORDER BY version DESC LIMIT 6 OFFSET ?",
            (p["name"], key, label(scope), offset),
        ).fetchall()
        entries = [
            dict(
                version=r["version"],
                sha=r["sha"],
                kind=r["kind"],
                created=r["created"],
                event=json.loads(r["body"]),
            )
            for r in rows[:5]
        ]
    else:
        rows = db.execute(
            "SELECT sha,kind,created,path,evidence FROM biz_trace WHERE project=? AND label=? "
            "ORDER BY id DESC LIMIT 6 OFFSET ?",
            (p["name"], key, offset),
        ).fetchall()
        entries = [
            dict(
                sha=r["sha"],
                kind=r["kind"],
                created=r["created"],
                path=r["path"],
                evidence=json.loads(r["evidence"]),
            )
            for r in rows[:5]
        ]
    return dict(history=entries, next_offset=offset + 5 if len(rows) > 5 else None)
