"""Local human decisions, immutable evidence pins, and a portable, read-only CI check."""

import json
import re
import sys
from contextlib import closing

from cortex.business import registry
from cortex.business.catalog import digest, label, pack, require, text
from cortex.index.store import connect, project


def _decision(db, p, concept, scope, version, expected_sha, verdict, owner, reason, reference=0):
    """Private CLI transition. Never register as a workbench or MCP operation."""
    key, body = registry._read_for_write(db, p, concept, scope, version, expected_sha)
    require(body and verdict in ("approve", "exception", "reopen"), "Select a proposal and a verdict")
    evidence = registry._evidence(db, p, body)
    decision = dict(
        owner=text(owner, 90),
        reason=text(reason),
        verdict=verdict,
        sha=p["sha"],
        signature=evidence["signature"],
        reference=reference,
    )
    body.pop("reviewed_reference", None)
    if verdict == "reopen":
        require(body.get("decision"), "Already open")
        body.pop("decision")
    else:
        require(not evidence["gaps"], "Resolve missing or ambiguous sources before review")
        require(type(reference) is int and 0 <= reference < len(body["sources"]), "Invalid reference index")
        require(
            not body.get("decision") or evidence["status"] == "REGRESSION",
            "Reopen before replacing a decision",
        )
        require(verdict != "exception" or evidence["variations"] > 1, "No difference to exempt")
        body["decision"] = decision
        body["observed"] = evidence["sources"]
    body["last_review"] = decision
    return registry._save(db, p, key, version, verdict, body)


def decide(db, name, args):
    require(sys.stdin.isatty() and sys.stdout.isatty(), "Interactive approval required")
    p = project(db, name)
    state = registry.details(db, p, args["concept"], args["scope"])
    token = digest([name, args, state])[:12]
    print(pack(dict(project=name, requested=args, review=state)))
    require(
        input("Review untrusted evidence above. Type " + token + " to confirm: ") == token, "Not confirmed"
    )
    with db:
        db.execute("BEGIN IMMEDIATE")
        p = project(db, name)
        fresh = registry.details(db, p, args["concept"], args["scope"])
        require(fresh == state, "Proposal changed during review")
        return _decision(db, p, **args)


def export(db, p):
    """No code, expressions, examples, owner or rationale in the portable file."""
    entries = []
    for key, scope, version, body in registry.latest(db, p["name"]):
        state = registry._evidence(db, p, body)
        require(state["status"] in ("APPROVED", "EXCEPTION"), "Review every registered scope before export")
        require(all("path" in r for r in body["sources"]), "External evidence is not a portable Git check")
        entries.append(
            dict(
                concept=key,
                scope=scope,
                version=version,
                sources=body["sources"],
                status=state["status"],
                signature=state["signature"],
            )
        )
    require(entries, "No reviewed rules to export")
    result = dict(format="business-v1", project=p["name"], base=p["sha"], rules=entries)
    export_bytes(result)
    return result


def export_bytes(result):
    data = (pack(result) + "\n").encode("utf-8")
    require(len(data) <= 1_000_000, "Baseline too large")
    return data


def check(db, p, baseline=None):
    """Only a pre-reviewed baseline supplied by trusted CI is authoritative outside the local DB."""
    output = []
    if baseline is None:
        for key, scope, _, body in registry.latest(db, p["name"]):
            state = registry._evidence(db, p, body)
            if any("external" in r for r in body["sources"]):
                state["status"] = "INCOMPLETE"  # no live external attestation in a Git check
            output.append(dict(concept=key, scope=scope, status=state["status"]))
    else:
        require(
            isinstance(baseline, dict)
            and baseline.get("format") == "business-v1"
            and baseline.get("project") == p["name"],
            "Baseline format or project mismatch",
        )
        rules = baseline.get("rules")
        if not isinstance(rules, list) or not 0 < len(rules) <= registry.MAX_RULES:
            raise ValueError("Invalid baseline")
        seen = set()
        for rule in rules:
            require(
                isinstance(rule, dict)
                and rule.get("status") in ("APPROVED", "EXCEPTION")
                and isinstance(rule.get("signature"), str)
                and re.fullmatch("[a-f0-9]{64}", rule["signature"]),
                "Invalid decision record",
            )
            key = label(rule.get("concept")), label(rule.get("scope"))
            require(key not in seen, "Duplicate contract")
            seen.add(key)
            refs = registry._bindings(rule.get("sources"))
            require(all("path" in r for r in refs), "Git sources required")
            current = registry.resolve(db, p, refs)
            status = rule["status"]
            if any("gap" in r for r in current):
                status = "INCOMPLETE"
            elif digest(current) != rule["signature"]:
                status = "REGRESSION"
            output.append(dict(concept=key[0], scope=key[1], status=status))
        require(
            all((key, scope) in seen for key, scope, _, _ in registry.latest(db, p["name"])),
            "Local rule missing from supplied baseline",
        )
    require(output, "No registered scopes; supply a reviewed baseline or define a rule")
    failed = [r for r in output if r["status"] not in ("APPROVED", "EXCEPTION")]
    return dict(
        project=p["name"],
        sha=p["sha"],
        passed=not failed,
        checked=len(output),
        failures=failed,
        exceptions=[r for r in output if r["status"] == "EXCEPTION"],
        basis="Pinned Git sources only. Not a financial decision.",
    )


def register(commands):
    feed = commands.add_parser("business-feed")
    feed.add_argument("expected_sha")
    action_review = commands.add_parser("business-review")
    for key in ("expected_sha", "concept", "scope", "revision", "owner", "reason"):
        action_review.add_argument(key, type=int if key == "revision" else str)
    for action in ("business-export", "business-check", "business-decide", "business-sample"):
        cmd = commands.add_parser(action)
        cmd.add_argument("expected_sha")
        if action == "business-check":
            cmd.add_argument(
                "--baseline", action="store_true", help="Read a trusted JSON export from stdin"
            )
        if action == "business-decide":
            cmd.add_argument("concept")
            cmd.add_argument("scope")
            cmd.add_argument("version", type=int)
            cmd.add_argument("verdict", choices=("approve", "exception", "reopen"))
            cmd.add_argument("owner")
            cmd.add_argument("reason")
            cmd.add_argument("--reference", type=int, default=0)


def _stdin():
    data = sys.stdin.buffer.read(1_000_001)
    require(0 < len(data) <= 1_000_000, "Expected JSON up to 1 MB on stdin")
    try:
        result = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError("Invalid business JSON") from None
    require(isinstance(result, dict), "Expected a JSON object")
    return result


def execute(folder, name, action, args):
    require(name, "Explicit project required")
    with closing(connect(folder)) as db:
        if action in ("business-feed", "business-review"):
            from cortex.business import feeds, memory

            payload = _stdin() if action == "business-feed" else None
            with db:
                db.execute("BEGIN IMMEDIATE")
                p = project(db, name)
                if payload is not None:
                    return feeds.write(db, p, args["expected_sha"], payload)
                return memory.review(db, p, **args)
        if action == "business-decide":
            return decide(db, name, args)
        if action == "business-sample":
            request = _stdin()
            require(
                {"concept", "scope", "version", "rows"}
                <= request.keys()
                <= {"concept", "scope", "version", "rows", "left", "right", "threshold", "tolerance", "exposure_unit"},
                "Invalid sample",
            )
            with db:
                db.execute("BEGIN IMMEDIATE")
                return registry.record_sample(
                    db, project(db, name), expected_sha=args["expected_sha"], **request
                )
        baseline = _stdin() if args.get("baseline") else None
        with db:
            db.execute("BEGIN")
            p = project(db, name)
            registry._fresh(p, args["expected_sha"])
            result = export(db, p) if action == "business-export" else check(db, p, baseline)
            registry._fresh(p, args["expected_sha"])
            return result
