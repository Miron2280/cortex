"""Explicit scope and source bindings. Re-evaluate the current snapshot, never trust cached status."""

import json
import re

from cortex.business.catalog import (
    digest,
    identifier,
    label,
    pack,
    page,
    require,
    safe,
    text,
)
from cortex.index import graph

MAX_RULES = 256
BLOCKING = {"CONFLICT", "INCOMPLETE", "REGRESSION", "REVIEW"}


def current(db, project, concept, scope):
    row = db.execute(
        "SELECT version,body FROM biz_log WHERE project=? AND concept=? AND scope=? "
        "ORDER BY version DESC LIMIT 1",
        (project, concept, scope),
    ).fetchone()
    return (row[0], json.loads(row[1])) if row else (0, {})


def _bindings(data):
    require(isinstance(data, list) and 1 <= len(data) <= 8, "Bind 1 to 8 distinct sources")
    bindings = []
    seen = set()
    for item in data:
        require(isinstance(item, dict), "Expected a source object")
        if "external" in item:
            require(
                set(item) == {"external", "revision", "expression"},
                "External facts need a revision and a formula",
            )
            from cortex.business.groups import compile_formula

            text(item["external"], 90)
            text(item["revision"], 80)
            expr = compile_formula(text(item["expression"], 350))["expression"]
            key = ("external", item["external"])
            entry = dict(item, expression=expr)
        else:
            require(
                {"path", "name"} <= item.keys() <= {"path", "name", "rename"},
                "Use path, name and optional rename",
            )
            key = ("git", text(item["path"], 300), text(item["name"], 80))
            rename = item.get("rename", {})
            require(
                identifier(item["name"])
                and isinstance(rename, dict)
                and len(rename) <= 16
                and all(identifier(k) and identifier(v) for k, v in rename.items()),
                "Invalid source or input names",
            )
            entry = dict(path=item["path"], name=item["name"], rename=rename)
        require(key not in seen, "Duplicate source")
        seen.add(key)
        bindings.append(entry)
    return bindings


def _resolve(db, p, ref) -> dict:
    from cortex.business.groups import compile_formula

    if "external" in ref:
        compiled = compile_formula(ref["expression"])
        return dict(
            external=ref["external"],
            revision=ref["revision"],
            provider="attested",
            expression=compiled["expression"],
            shape=digest(compiled["shape"]),
            inputs=compiled["inputs"],
            grouped=compiled["grouped"],
        )
    path, name = ref["path"], ref["name"]
    result = dict(path=path, name=name)
    gap = db.execute("SELECT issue FROM biz_gap WHERE project=? AND path=?", (p["name"], path)).fetchone()
    if gap and gap[0] in ("incomplete", "ambiguous", "parse_failed", "size_limit", "binary"):
        return dict(result, gap=gap[0])
    hits = db.execute(
        """SELECT line,provider,expression,oid FROM biz_active
               WHERE project=? AND path=? AND name=? AND version=? ORDER BY line LIMIT 2""",
        (p["name"], path, name, graph.VERSION),
    ).fetchall()
    if len(hits) != 1:
        return dict(result, gap="ambiguous" if hits else "missing")
    row = hits[0]
    result.update(line=row["line"], provider=row["provider"], blob=row["oid"])
    if row["provider"].startswith(("guarded:", "local:")):
        return dict(result, gap="context_required")
    if not row["expression"]:
        return dict(result, gap="unsupported")
    from cortex.business.groups import Metric

    original = Metric(row["expression"])
    names = ref.get("rename", {})
    inputs = original.inputs
    if not set(names).issubset(inputs) or len({names.get(i, i) for i in inputs}) != len(inputs):
        return dict(result, gap="invalid_input_mapping")
    expression = original.renamed(names)
    try:
        parsed = compile_formula(expression)
    except ValueError:
        return dict(result, gap="invalid_input_mapping")
    if set(parsed["inputs"]) != {names.get(i, i) for i in inputs}:
        return dict(result, gap="invalid_input_mapping")
    return dict(
        result,
        expression=parsed["expression"],
        inputs=parsed["inputs"],
        shape=digest(parsed["shape"]),
        grouped=parsed["grouped"],
    )


def resolve(db, p, refs):
    return [_resolve(db, p, r) for r in refs]


def _evidence(db, p, body) -> dict:
    sources = resolve(db, p, body["sources"])
    signature = digest(sources)
    gaps = [dict(index=i, reason=r["gap"]) for i, r in enumerate(sources) if "gap" in r]
    variants = {r["shape"] for r in sources if "shape" in r}
    decision = body.get("decision")
    sample = body.get("sample")
    if sample and sample["signature"] != signature:
        sample = None
    if gaps:
        status = "INCOMPLETE"
    elif decision:
        if decision["signature"] != signature:
            status = "REGRESSION"
        elif decision["verdict"] == "exception":
            status = "EXCEPTION"
        elif len(variants) != 1:
            status = "REGRESSION"
        else:
            status = "APPROVED"
    elif sample and (sample["different"] or sample["flips"] or sample["sign_changes"]):
        status = "CONFLICT"
    elif len(variants) > 1:
        status = "REVIEW"
    else:
        status = "OBSERVED"
    return dict(
        status=status,
        signature=signature,
        sources=sources,
        variations=len(variants),
        gaps=gaps,
        impact=sample,
        stale_sample=bool(body.get("sample") and not sample),
    )


def details(db, p, concept, scope):
    key, use = label(concept), label(scope)
    version, body = current(db, p["name"], key, use)
    require(version, "No proposal for this concept and scope")
    result = _evidence(db, p, body)
    result.update(
        concept=key,
        scope=use,
        version=version,
        definition=body["definition"],
        decision=body.get("decision"),
        task=body.get("task", ""),
        bindings=body["sources"],
    )
    if result["status"] in BLOCKING:
        result["next"] = (
            "Stop before applying this rule. Verify inputs, compare outcomes and ask the decision owner."
        )
    if body.get("decision"):
        result["reference"] = body.get(
            "reviewed_reference", body["observed"][body["decision"]["reference"]]
        )
    result["input_difference"] = sorted(
        {
            field
            for r in result["sources"]
            for field in r.get("inputs", ())
            if any(field not in s.get("inputs", ()) for s in result["sources"])
        }
    )
    return result


def latest(db, project):
    for row in db.execute(
        """SELECT l.concept,l.scope,l.version,l.body FROM biz_log l JOIN
            (SELECT concept,scope,max(version) AS rev FROM biz_log WHERE project=? GROUP BY concept,scope) c
            ON c.concept=l.concept AND c.scope=l.scope AND c.rev=l.version
            WHERE l.project=? ORDER BY l.concept,l.scope LIMIT ?""",
        (project, project, MAX_RULES + 1),
    ):
        yield row[0], row[1], row[2], json.loads(row[3])


def summary(key, scope, version, result):
    impact = result.get("impact") or {}
    return dict(
        concept=key,
        scope=scope,
        version=version,
        status=result["status"],
        variations=result["variations"],
        compared=impact.get("compared", 0),
        different=impact.get("different", 0),
        flips=impact.get("flips", 0),
    )


def leads(db, p, concept="", path="", offset=0):
    page(offset)
    items = suggestions(db, p, concept, path, offset, 11)
    return dict(
        items=items[:10],
        next_offset=offset + 10 if len(items) > 10 else None,
        basis="Same name, different formula. Verify intent, inputs and units first.",
    )


def suggestions(db, p, concept="", path="", offset=0, limit=10):
    # Group only for navigation. Matching names do not establish matching intent or units.
    args = [p["name"], graph.VERSION]
    where = "s.project=? AND s.version=?"
    if concept:
        where += " AND s.label=?"
        args.append(label(concept))
    if path:
        where += " AND s.label IN (SELECT t.label FROM biz_active t WHERE t.project=? AND t.path=? AND t.version=?)"
        args.append(p["name"])
        args.append(text(path, 300))
        args.append(graph.VERSION)
    return [
        dict(concept=r[0], scope="", status="REVIEW", sources=r[1], variations=r[2])
        for r in db.execute(
            "SELECT s.label,count(*),count(DISTINCT s.shape) FROM biz_active s WHERE "
            + where
            + " GROUP BY s.label HAVING count(DISTINCT s.path)>1 AND count(DISTINCT s.shape)>1 "
            "ORDER BY s.label LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )
    ]


def report(db, p, concept="", scope="", offset=0, only_open=False):
    page(offset)
    require(type(only_open) is bool, "only_open must be boolean")
    if scope != "":
        return details(db, p, concept, scope)
    require(isinstance(concept, str), "Invalid concept")
    items = []
    for key, use, version, body in latest(db, p["name"]):
        if concept and key != label(concept):
            continue
        state = _evidence(db, p, body)
        if not only_open or state["status"] in BLOCKING or not body.get("decision"):
            item = summary(key, use, version, state)
            sample = state.get("impact") or {}
            item["missing"] = sample.get("missing")
            item["measurement"] = ("stale" if state["stale_sample"] else "none" if not sample
                                   else "partial" if sample["missing"] else "complete")
            if "movement" in sample:
                item.update(movement=sample["movement"], left_index=sample["left_index"],
                            right_index=sample["right_index"])
            items.append(item)
    return dict(
        items=items[offset : offset + 10],
        next_offset=offset + 10 if len(items) > offset + 10 else None,
        total=len(items),
        basis="Explicit scopes. For automatic drafts and unresolved findings use business_cards.",
    )


def review_hints(db, p, path="", task="", question="", paths=()):
    hints = []
    words = set(re.findall(r"\w+", question.casefold()))
    for key, use, version, body in latest(db, p["name"]):
        files = {r["path"] for r in body["sources"] if "path" in r}
        if path and path not in files:
            continue
        if question and not (
            (task and task == body.get("task"))
            or files.intersection(paths)
            or key in words
            or key in question.casefold().split()
            or body["definition"]["title"].casefold() in question.casefold()
        ):
            continue
        state = _evidence(db, p, body)
        hint = summary(key, use, version, state)
        hint["next"] = "business"
        hints.append(hint)
    hints.sort(key=lambda i: i["status"] not in BLOCKING)
    if not hints:
        seen = set()
        for word in sorted(words)[:10]:
            if identifier(word):
                for item in suggestions(db, p, word, limit=1):
                    seen.add(item["concept"])
                    hints.append(item)
        for source in [path] if path else list(dict.fromkeys(paths))[:3]:
            if len(hints) >= 4:
                break
            if safe(source, 300):
                for item in suggestions(db, p, path=source, limit=4):
                    if item["concept"] not in seen:
                        hints.append(item)
                        seen.add(item["concept"])
        for item in hints:
            item["next"] = "business_candidates"
    from cortex.business import memory

    auto = memory.hints(db, p, question=question, path=path, paths=paths)
    hints = (
        [h for h in hints if h["status"] in BLOCKING]
        + auto
        + [h for h in hints if h["status"] not in BLOCKING]
    )
    for item in hints:
        if item["status"] in BLOCKING:
            item["caution"] = "Verify the applicable rule before acting."
    return hints


def atlas_rows(db, p) -> dict:
    items = []
    for key, use, version, body in latest(db, p["name"]):
        state = _evidence(db, p, body)
        item = summary(key, use, version, state)
        item["sources"] = [
            dict(path=r["path"], line=r["line"], name=r["name"])
            for r in state["sources"]
            if "path" in r and "line" in r
        ]
        if item["sources"]:
            items.append(item)
    from cortex.business import memory

    assigned = {(i["concept"], i["scope"]) for i in items}
    for card in memory._current(db, p["name"]):
        if card["sources"] and (card["concept"], card["scope"]) not in assigned:
            items.append(
                dict(
                    memory.summary(card),
                    sources=[
                        {k: s[k] for k in ("path", "line", "name")}
                        for s in card["sources"]
                    ],
                )
            )
    items.sort(key=lambda i: i["status"] not in BLOCKING)
    return dict(items=items[:48], limited=len(items) > 48)


def _fresh(p, expected_sha):
    from cortex.index.brief import workspace

    require(
        expected_sha == p["sha"] and workspace(p)["state"] == "matches", "Expected a clean indexed HEAD"
    )


def _read_for_write(db, p, concept, scope, version, expected_sha):
    key = label(concept), label(scope)
    _fresh(p, expected_sha)
    number, body = current(db, p["name"], *key)
    require(type(version) is int and number == version, "Business version changed; read it again")
    return key, body


def _save(db, p, key, version, kind, body):
    raw = pack(body)
    require(len(raw) <= 17000, "Reduce the rule size")
    db.execute(
        "INSERT INTO biz_log(project,concept,scope,version,sha,kind,body) VALUES(?,?,?,?,?,?,?)",
        (p["name"], *key, version + 1, p["sha"], kind, raw),
    )
    _fresh(p, p["sha"])
    return summary(key[0], key[1], version + 1, _evidence(db, p, body))


def propose(db, p, concept, scope, version, expected_sha, definition, sources, task=""):
    key, previous = _read_for_write(db, p, concept, scope, version, expected_sha)
    require(not previous.get("decision"), "Only an explicit operator decision may reopen a rule")
    require(
        isinstance(definition, dict)
        and {"title", "purpose", "unit", "grain"}
        <= definition.keys()
        <= {"title", "purpose", "unit", "grain", "period", "owner", "basis", "rounding"},
        "Define title, purpose, unit and grain; optional period, owner, basis and rounding",
    )
    for value in definition.values():
        text(value)
    require(
        isinstance(task, str) and (not task or safe(task, 80) and re.fullmatch(r"[\w.-]+", task)),
        "Invalid task",
    )
    if not version:
        require(
            db.execute(
                "SELECT count(*) FROM biz_log WHERE project=? AND version=1", (p["name"],)
            ).fetchone()[0]
            < MAX_RULES,
            "Project rule limit",
        )
    refs = _bindings(sources)
    body = dict(definition=definition, sources=refs, task=task)
    evidence = _evidence(db, p, body)
    require(
        not evidence["gaps"],
        "Source missing, ambiguous, unsupported or unmapped; inspect business_candidates",
    )
    body["observed"] = evidence["sources"]
    return _save(db, p, key, version, "propose", body)


def _compare(state, left, right, rows, threshold, tolerance, exposure_unit) -> dict:
    from cortex.business.impact import unpack
    from cortex.business.groups import measure

    sources = state["sources"]
    require(
        not state["gaps"]
        and type(left) is int
        and type(right) is int
        and left != right
        and 0 <= left < len(sources)
        and 0 <= right < len(sources),
        "Choose two available source indices",
    )
    inputs, exposure = unpack(rows, exposure_unit)
    result = measure(sources[left]["expression"], sources[right]["expression"], inputs,
                     threshold, tolerance, exposure=exposure)
    return dict(
        **result,
        left_index=left,
        right_index=right,
        signature=state["signature"],
        basis="Same supplied inputs, not losses or proof of equivalence.",
    )


def what_if(db, p, concept, scope, rows, left=0, right=1, threshold=None, tolerance="0", exposure_unit=None):
    state = details(db, p, concept, scope)
    return _compare(state, left, right, rows, threshold, tolerance, exposure_unit)


def record_sample(
    db, p, concept, scope, version, expected_sha, rows, left=0, right=1, threshold=None, tolerance="0", exposure_unit=None
):
    key, body = _read_for_write(db, p, concept, scope, version, expected_sha)
    require(body, "Propose a rule first")
    evidence = _evidence(db, p, body)
    result = _compare(evidence, left, right, rows, threshold, tolerance, exposure_unit)
    require(result["compared"] > 0, "No comparable rows; no evidence saved")
    if body.get("decision"):
        body.setdefault("reviewed_reference", body["observed"][body["decision"]["reference"]])
    body["observed"] = evidence["sources"]
    # Do not log example values, individual deltas or the input dataset.
    body["sample"] = {
        k: result[k]
        for k in (
            "left_index",
            "right_index",
            "signature",
            "total",
            "compared",
            "missing",
            "different",
            "flips",
            "sign_changes",
            "max_abs_delta",
        )
    }
    if "movement" in result:
        body["sample"]["movement"] = result["movement"]
    body["sample"].update(
        threshold=str(threshold) if threshold is not None else None,
        tolerance=str(tolerance),
        revision=p["sha"],
    )
    return _save(db, p, key, version, "measure", body)
