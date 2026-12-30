"""Project-local discovery journal. Never writes explicit business decisions."""

import json
import re
from collections import defaultdict
from decimal import Decimal

from cortex.business.catalog import digest, identifier, label, pack, page, require, safe
from cortex.business.groups import Metric, compile_formula, measure
from cortex.business.vocabulary import LEXICON, classify, compact, eligible, topics
from cortex.index import graph

SCHEMA = """
CREATE TABLE IF NOT EXISTS biz_feed_log(
 id INTEGER PRIMARY KEY, project TEXT, provider TEXT, sha TEXT, revision TEXT, checked TEXT, state TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS biz_discovery(
 project TEXT, concept TEXT, scope TEXT, revision INTEGER, sha TEXT, kind TEXT,
 fingerprint TEXT, body TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(project,concept,scope,revision));
CREATE TABLE IF NOT EXISTS biz_feed(
 project TEXT, provider TEXT, revision TEXT, checked TEXT, state TEXT, body TEXT,
 PRIMARY KEY(project,provider));
"""


def _scope(path, dims):
    domain = "general"
    for key in ("pricing", "finance", "sales", "marketing", "analytics", "cards"):
        if key in path.lower().split("/"):
            domain = key
            break
    market = re.findall(r"(?i)(?:^|[./_])(wb|ozon)(?=[./_]|$)", path)
    return "_".join([domain, *sorted({v.lower() for v in market}), *dims])


def _normalized(expr):
    # Canonicalize spelling only; never assume that net sales and turnover are aliases.
    raw = Metric(expr)
    mapping = {word: compact(word) for word in raw.inputs}
    if len(set(mapping.values())) != len(mapping) or not all(
        identifier(v) for v in mapping.values()
    ):
        raise ValueError("Ambiguous input names")
    canonical = raw.renamed(mapping)
    parsed = compile_formula(canonical)
    require(set(parsed["inputs"]) == set(mapping.values()), "Invalid normalization")
    return {
        "normalized": canonical,
        "inputs": parsed["inputs"],
        "grouped": parsed["grouped"],
        "shape": digest(
            re.sub(
                r"(?<![\w.])\d+(?:\.\d+)?(?:E[+-]?\d+)?(?!\w)",
                lambda m: str(Decimal(m[0]).as_integer_ratio()),
                parsed["shape"],
            )
        ),
    }


def _sources(db, project):
    query = """SELECT s.path,s.name,s.line,s.provider,s.expression,s.oid,g.issue
        FROM biz_active s LEFT JOIN biz_gap g ON s.project=g.project AND s.path=g.path
        WHERE s.project=? AND s.version=? ORDER BY s.path,s.line,s.name,s.provider"""
    for path, name, line, provider, expr, oid, issue in db.execute(
        query, (project, graph.VERSION)
    ):
        tag = classify(name, path)
        if not tag or not eligible(path):
            continue
        key, dims = tag
        source = {
            "path": path,
            "name": name,
            "line": line,
            "provider": provider,
            "expression": expr,
            "blob": oid,
            "context": provider.startswith(("guarded:", "local:")),
            "issue": issue or "",
        }
        try:
            source.update(_normalized(expr))
        except (ValueError, ArithmeticError, RecursionError):
            source["issue"] = "unresolved_formula"
        yield (key, _scope(path, dims)), source


def _describe(key, scope, sources, limited):
    title, purpose, _ = LEXICON[key]
    words = scope.split("_")
    unit = "percent" if "percent" in words else "RUB" if "rub" in words else "unknown"
    if key == "duration_estimate":
        unit = "seconds"
    grouped = {s.get("grouped") for s in sources}
    grain = "group" if grouped == {True} else "row" if grouped == {False} else "unknown"
    if "unit" in words:
        grain = "per unit"
    shapes = {s["shape"] for s in sources if "shape" in s}
    flags = []
    if len(shapes) > 1:
        flags.append("different_formulas")
    if any(s["context"] for s in sources):
        flags.append("check_branches")
    if any(s["issue"] for s in sources) or limited:
        flags.append("partial_sources")
    if len(grouped) > 1:
        flags.append("different_grain")
    if unit == "unknown":
        flags.append("confirm_unit")
    if len({s["path"] for s in sources}) == 1:
        flags.append("single_file")
    status = (
        "INCOMPLETE"
        if "partial_sources" in flags
        else "REVIEW"
        if flags
        else "OBSERVED"
    )
    return {
        "concept": key,
        "scope": scope,
        "title": title,
        "purpose": purpose,
        "grain": grain,
        "unit": unit,
        "status": status,
        "reasons": flags,
        "sources": sources,
        "limited": limited,
        "variations": len(shapes),
        "aliases": sorted({s["name"] for s in sources}),
        "inputs": sorted({i for s in sources for i in s.get("inputs", [])}),
    }


def _latest(db, project):
    return {
        (r[0], r[1]): tuple(r[2:])
        for r in db.execute(
            """
        SELECT x.concept,x.scope,x.revision,x.kind,x.fingerprint,x.body,x.sha FROM biz_discovery x
        JOIN (SELECT concept,scope,max(revision) AS last FROM biz_discovery WHERE project=?
              GROUP BY concept,scope) AS y ON x.concept=y.concept AND x.scope=y.scope
              AND x.revision=y.last WHERE x.project=?""",
            (project, project),
        )
    }


def _unavailable(db, project):
    # A failed worker retains the previous source rows but withdraws their live stamp.
    result = set()
    for path, name in db.execute(
        "SELECT s.path,s.name FROM biz_source s JOIN biz_gap g ON g.project=s.project "
        "AND g.path=s.path WHERE s.project=? AND g.issue='parse_failed'",
        (project,),
    ):
        hit = classify(name, path)
        if hit and eligible(path):
            result.add((hit[0], _scope(path, hit[1])))
    return result


def refresh(db, project, sha):
    """In the index transaction only. An overlay works on a private SQLite copy."""
    from cortex.business.feeds import snapshots

    by_key = defaultdict(list)
    overflow = {}
    for pair, source in _sources(db, project):
        if len(by_key[pair]) < 32:
            by_key[pair].append(source)
        else:
            # Fold the entire sorted tail, even though only the first 32 fit on the card.
            overflow[pair] = digest([overflow.get(pair), source])
    pointers = snapshots(db, project, by_key)
    previous = _latest(db, project)
    for pair in sorted((set(previous) | set(by_key)) - _unavailable(db, project)):
        revision, kind, before, raw, _ = previous.get(pair, (0, "", "", "", ""))
        if pair in by_key:
            card = _describe(*pair, by_key[pair], pair in overflow)
            if pair in overflow:
                card["tail_digest"] = overflow[pair]
            card["external_versions"] = pointers.get(pair, {})
            after = digest(card)
            if before == after and kind != "removed":
                continue
            if not revision:
                event = "discovered"
            elif (
                json.loads(raw).get("external_versions", {})
                != card["external_versions"]
            ):
                event = "external_change"
            else:
                event = "source_change"
        else:
            card = json.loads(raw)
            if not card["sources"]:
                continue
            card.pop("reviewed", None)
            card.pop("tail_digest", None)
            card.update(
                sources=[],
                status="INCOMPLETE",
                reasons=["source_missing"],
                variations=0,
                limited=False,
                external_versions={},
            )
            after = digest(card)
            event = "removed"
        db.execute(
            "INSERT INTO biz_discovery(project,concept,scope,revision,sha,kind,fingerprint,body) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (project, *pair, revision + 1, sha, event, after, pack(card)),
        )


def _current(db, project):
    unavailable = _unavailable(db, project)
    active = {
        (path, name, line, provider, oid)
        for path, name, line, provider, oid in db.execute(
            "SELECT path,name,line,provider,oid FROM biz_active WHERE project=? AND version=?",
            (project, graph.VERSION),
        )
    }
    for pair, (rev, kind, fp, raw, sha) in sorted(_latest(db, project).items()):
        card = json.loads(raw)
        if pair in unavailable or (
            kind != "removed"
            and any(
                (s["path"], s["name"], s["line"], s["provider"], s["blob"])
                not in active
                for s in card["sources"]
            )
        ):
            card.update(status="INCOMPLETE", sources=[], reasons=["reindex_required"])
        if kind in ("source_change", "external_change"):
            card["reasons"].append(kind)
            if card["status"] == "OBSERVED":
                card["status"] = "REVIEW"
        if kind == "reviewed" and "reindex_required" not in card["reasons"]:
            card["status"] = "OBSERVED"
            card["reasons"] = []
        card.update(
            revision=rev, fingerprint=fp, observed_sha=sha, event=kind, draft=True
        )
        yield card


def summary(c):
    return {
        k: c[k]
        for k in (
            "concept",
            "scope",
            "status",
            "title",
            "reasons",
            "revision",
            "variations",
            "draft",
        )
    }


def _usage(db, project, card):
    rows = []
    for s in card["sources"][:8]:
        owner = db.execute(
            "SELECT x.symbol FROM symbols x JOIN files f ON f.rowid=x.fid "
            "WHERE f.project=? AND f.path=? AND x.start<=? AND x.stop>=? "
            "ORDER BY x.stop-x.start,x.symbol LIMIT 1",
            (project, s["path"], s["line"], s["line"]),
        ).fetchone()
        if owner and identifier(owner[0]):
            rows.append(
                {
                    "path": s["path"],
                    "line": s["line"],
                    "owner": owner[0],
                    "name": s["name"],
                    "kind": "enclosing",
                }
            )
    for name in card["aliases"][:8]:
        for path, line, owner in db.execute(
            "SELECT DISTINCT f.path,r.line,r.owner FROM refs r "
            "JOIN files f ON f.rowid=r.fid WHERE f.project=? AND r.symbol=? ORDER BY 1,2 LIMIT 5",
            (project, name),
        ):
            if safe(path, 300) and identifier(owner):
                rows.append({"path": path, "line": line, "owner": owner, "name": name})
    return rows[:10]


def report(db, p, concept="", scope="", path="", only_open=False, offset=0) -> dict:
    from cortex.business.feeds import related

    page(offset)
    require(type(only_open) is bool, "Invalid filter")
    require(not path or safe(path, 300), "Invalid path")
    key = label(concept) if concept else ""
    if scope:
        require(key and identifier(scope), "Specify the concept and scope")
    results = []
    for c in _current(db, p["name"]):
        if (
            key
            and key != c["concept"]
            and key not in [w.casefold() for w in c["aliases"]]
        ):
            continue
        if path and not any(s["path"] == path for s in c["sources"]):
            continue
        if only_open and not c["reasons"]:
            continue
        if scope:
            if scope == c["scope"]:
                c["possible_uses"] = _usage(db, p["name"], c)
                c["external"] = related(db, p["name"], c["concept"], scope=c["scope"])
                c["depends_on"] = [
                    {"concept": k, "scope": v}
                    for (k, v) in _latest(db, p["name"])
                    if k != c["concept"]
                    and (v == scope or scope.startswith(v + "_"))
                    and any(
                        (hit := classify(word, "pricing")) and hit[0] == k
                        for word in c["inputs"]
                    )
                ]
                c["basis"] = (
                    "Observed fragments, not an approved rule. Verify units, branches and input sources."
                )
                return c
        else:
            results.append(summary(c))
    require(not scope, "Unknown discovery scope")
    results.sort(
        key=lambda c: (not c["reasons"], -c["variations"], c["concept"], c["scope"])
    )
    return {
        "items": results[offset : offset + 10],
        "total": len(results),
        "next_offset": offset + 10 if len(results) > offset + 10 else None,
    }


def history(db, p, concept, scope, offset=0):
    page(offset)
    rows = db.execute(
        "SELECT revision,sha,kind,body,created FROM biz_discovery WHERE project=? AND concept=? "
        "AND scope=? ORDER BY revision DESC LIMIT 6 OFFSET ?",
        (p["name"], label(concept), label(scope), offset),
    ).fetchall()
    return {
        "items": [
            {"revision": r, "sha": s, "event": k, "time": t, "card": json.loads(b)}
            for r, s, k, b, t in rows[:5]
        ],
        "next_offset": offset + 5 if len(rows) > 5 else None,
    }


def hints(db, p, question="", path="", paths=()):
    wanted = topics(question) if question else set()
    matches = []
    for c in _current(db, p["name"]):
        files = {s["path"] for s in c["sources"]}
        if path and path not in files:
            continue
        if question and not (
            wanted.intersection([c["concept"]]) or files.intersection(paths)
        ):
            continue
        if not (question or path or files.intersection(paths)) or (
            c["event"] == "reviewed" and not c["reasons"]
        ):
            continue
        matches.append(
            dict(
                summary(c),
                next="business_cards",
                caution="Check the draft before changing a calculation.",
            )
        )
    matches.sort(
        key=lambda c: (c["concept"] not in wanted, not c["reasons"], -c["variations"])
    )
    return matches


def probe(
    db,
    p,
    concept,
    scope,
    revision,
    rows,
    left=0,
    right=1,
    threshold=None,
    tolerance="0",
    exposure_unit=None,
):
    from cortex.business.impact import unpack

    require(identifier(concept) and identifier(scope), "Select a card")
    card = report(db, p, concept, scope)
    require(
        type(revision) is int and revision == card["revision"] and not card["limited"],
        "Refresh the draft",
    )
    sources = card["sources"]
    require(
        type(left) is int
        and type(right) is int
        and 0 <= left < len(sources)
        and 0 <= right < len(sources)
        and left != right,
        "Select two fragments",
    )
    a, b = sources[left], sources[right]
    require(
        not a["issue"]
        and not b["issue"]
        and a["inputs"] == b["inputs"]
        and a["grouped"] == b["grouped"],
        "Not comparable: verify grain and inputs",
    )
    inputs, weights = unpack(rows, exposure_unit)
    result = measure(
        a["normalized"], b["normalized"], inputs, threshold, tolerance, exposure=weights
    )
    return dict(
        **result,
        revision=revision,
        left_index=left,
        right_index=right,
        basis="Selected arithmetic fragments only. No branch selection, no external data, no approval.",
    )


def review(db, p, expected_sha, concept, scope, revision, owner, reason):
    """Acknowledge this exact draft, not an approval or a portable baseline."""
    from cortex.business.catalog import text
    from cortex.business.registry import _fresh

    _fresh(p, expected_sha)
    require(identifier(concept) and identifier(scope), "Select a card")
    c = report(db, p, concept, scope)
    require(
        type(revision) is int
        and c["revision"] == revision
        and c["reasons"]
        and c["event"] != "reviewed"
        and "reindex_required" not in c["reasons"],
        "Review the latest open revision",
    )
    raw = _latest(db, p["name"])[c["concept"], scope][3]
    saved = json.loads(raw)
    saved["reviewed"] = {"owner": text(owner, 60), "reason": text(reason, 160)}
    db.execute(
        "INSERT INTO biz_discovery(project,concept,scope,revision,sha,kind,fingerprint,body) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (
            p["name"],
            c["concept"],
            scope,
            revision + 1,
            expected_sha,
            "reviewed",
            c["fingerprint"],
            pack(saved),
        ),
    )
    return {
        "concept": c["concept"],
        "scope": scope,
        "revision": revision + 1,
        "decision": False,
        "acknowledged": True,
    }
