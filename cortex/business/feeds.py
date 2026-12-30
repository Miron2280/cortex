"""Bounded, local-only import of external observations. No remote endpoint or query in MCP."""

import json
import re
from datetime import UTC, datetime

from cortex.business.catalog import digest, identifier, pack, require, safe
from cortex.business.discovery import _identifier
from cortex.business.groups import compile_formula
from cortex.business.vocabulary import LEXICON, SUFFIXES, classify

_EXCLUSIVE = ({"fact", "norm", "plan"}, {"percent", "rub"}, {"fbo", "fbs"})


def _dimensions(row):
    actual = set(row.get("dimensions", []))
    if hit := classify(row["name"], row["location"]):
        actual.update(hit[1])
    if row["role"] == "plan":
        actual.add("plan")
    return actual


def _reference(item):
    require(
        isinstance(item, dict)
        and {"concept", "location", "name", "role", "line"}
        <= item.keys()
        <= {
            "concept",
            "location",
            "name",
            "role",
            "line",
            "expression",
            "terms",
            "dimensions",
        },
        "Invalid source",
    )
    require(
        identifier(item["concept"])
        and item["concept"] in LEXICON
        and identifier(item["name"])
        and _identifier(item["name"])
        and safe(item["location"], 220)
        and re.fullmatch(r"[\w.]+", item["location"])
        and item["role"]
        in (
            "field",
            "aggregate",
            "formula",
            "conditional",
            "plan",
            "per_unit",
            "derived",
        )
        and type(item["line"]) is int
        and 0 <= item["line"] <= 10_000_000,
        "Unsafe source",
    )
    dims = item.get("dimensions", [])
    require(
        isinstance(dims, list)
        and len(dims) <= len(SUFFIXES)
        and all(isinstance(d, str) and d in SUFFIXES for d in dims)
        and len(dims) == len(set(dims))
        and all(len(_dimensions(item) & group) <= 1 for group in _EXCLUSIVE),
        "Invalid source dimensions",
    )
    terms = item.get("terms", [])
    require(
        isinstance(terms, list)
        and len(terms) <= 18
        and all(identifier(x) and _identifier(x) for x in terms),
        "Invalid terms",
    )
    if "expression" in item:
        require(
            safe(item["expression"], 350) and item["role"] in ("aggregate", "formula"),
            "Invalid expression",
        )
        require(
            all(_identifier(x) for x in compile_formula(item["expression"])["inputs"]),
            "Private field",
        )
    return item


def write(db, p, sha, request):
    from cortex.index.store import git

    require(
        sha == p["sha"] == git(p["root"], "rev-parse", "--verify", "HEAD"),
        "Wrong project revision",
    )
    require(
        isinstance(request, dict)
        and set(request) == {"provider", "items", "state", "previous", "revision"},
        "Invalid feed",
    )
    provider, items, state = request["provider"], request["items"], request["state"]
    require(
        provider in ("1c", "clickhouse")
        and state in ("complete", "partial", "unavailable")
        and isinstance(items, list)
        and len(items) <= 128
        and (state != "unavailable" or not items)
        and safe(request["revision"], 80)
        and re.fullmatch(r"[a-zA-Z0-9._:-]+", request["revision"]),
        "Invalid batch",
    )
    data = pack([_reference(item) for item in items])
    previous = db.execute(
        "SELECT revision,body,state,checked FROM biz_feed WHERE project=? AND provider=?",
        (p["name"], provider),
    ).fetchone()
    require(
        request["previous"] == (digest(list(previous)) if previous else ""),
        "Stale feed",
    )
    require(len(data.encode()) <= 100_000, "Feed too large")
    now = datetime.now(UTC).isoformat()
    db.execute(
        "INSERT OR REPLACE INTO biz_feed VALUES(?,?,?,?,?,?)",
        (p["name"], provider, request["revision"], now, state, data),
    )
    if not previous or (previous[0], previous[1], previous[2]) != (
        request["revision"],
        data,
        state,
    ):
        db.execute(
            "INSERT INTO biz_feed_log(project,provider,sha,revision,checked,state,body) VALUES(?,?,?,?,?,?,?)",
            (p["name"], provider, sha, request["revision"], now, state, data),
        )
        from cortex.business.memory import refresh

        refresh(db, p["name"], sha)
    return {"provider": provider, "count": len(items), "checked": now, "state": state}


def _compatible(row, scope):
    if not scope:
        return True
    actual = _dimensions(row)
    requested = set(scope.split("_"))
    for group in _EXCLUSIVE:
        left, right = requested & group, actual & group
        if left and right and left != right:
            return False
    return True


def snapshots(db, project, pairs):
    out = {}
    for provider, state, body in db.execute(
        "SELECT provider,state,body FROM biz_feed WHERE project=?", (project,)
    ):
        grouped = {}
        for row in json.loads(body):
            grouped.setdefault(row["concept"], []).append(row)
        for key, scope in pairs:
            matching = [r for r in grouped.get(key, []) if _compatible(r, scope)]
            if matching:
                out.setdefault((key, scope), {})[provider] = digest(
                    [state, sorted(map(pack, matching))]
                )
    return out


def related(db, project, concept="", *, scope="", offset=0):
    rows = []
    checks = []
    for provider, revision, checked, state, body in db.execute(
        "SELECT provider,revision,checked,state,body FROM biz_feed WHERE project=? ORDER BY provider",
        (project,),
    ):
        age = (datetime.now(UTC) - datetime.fromisoformat(checked)).total_seconds()
        checks.append(
            {
                "provider": provider,
                "revision": revision,
                "checked": checked,
                "state": state if 0 <= age < 86400 else "stale",
            }
        )
        for item in json.loads(body):
            if (not concept or item["concept"] == concept) and _compatible(item, scope):
                rows.append(dict(item, provider=provider))
    # Keep both providers on the first page even when one has many columns.
    rows.sort(
        key=lambda i: (
            i["role"] not in ("formula", "aggregate"),
            i["role"] == "field",
            i["location"],
            i["name"],
        )
    )
    return {
        "checks": checks,
        "items": rows[offset : offset + 12],
        "total": len(rows),
        "next_offset": offset + 12 if len(rows) > offset + 12 else None,
        "basis": "Possible analogues only. A field does not establish a formula or common grain.",
    }


def browse(db, p, concept="", offset=0):
    from cortex.business.catalog import page

    page(offset)
    require(
        isinstance(concept, str) and (not concept or concept in LEXICON),
        "Unknown topic",
    )
    return related(db, p["name"], concept, offset=offset)
