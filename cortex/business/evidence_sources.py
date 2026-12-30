"""Convert bounded schema reads to leads. Network and authentication belong to the host."""

import re

from cortex.business.catalog import require
from cortex.business.discovery import _identifier
from cortex.business.groups import compile_formula
from cortex.business.vocabulary import classify


def columns(records):
    """The caller supplies rows of (database, table, column). No data or SQL is needed."""
    result = []
    for i, (database, table, name) in enumerate(records):
        require(i < 1000, "Truncated schema")
        if not all(
            isinstance(s, str) and _identifier(s) for s in (database, table, name)
        ):
            continue
        hit = classify(name, database + "/" + table)
        if hit:
            role = (
                "per_unit"
                if "unit" in hit[1] or "per_unit" in table.lower()
                else "field"
            )
            result.append(
                {
                    "concept": hit[0],
                    "location": database + "." + table,
                    "name": name,
                    "line": 0,
                    "role": role,
                }
            )
    return result


def report_schema(location, text):
    """Read a textual SKD export. Prefer the actual totals over zero placeholders."""
    require(isinstance(text, str) and len(text) <= 500_000, "Report too large")
    rows = text.splitlines()
    names = {}
    for i, line in enumerate(rows, 1):
        m = re.fullmatch(r'\s*(\w+)\s+\("([^"\n]{1,100})"\)\s*=.*', line)
        if not m or not _identifier(m[1]):
            continue
        hit = classify(m[2].replace(" ", "")) or classify(m[1])
        if hit and "%" not in m[2]:
            names.setdefault(m[1], set()).add((hit, i))
    items = []
    for name, pairs in names.items():
        if len(pairs) != 1:
            continue
        (key, dimensions), source = next(iter(pairs))
        ref: dict = {
            "concept": key,
            "location": location,
            "name": name,
            "line": source,
            "role": "field",
        }
        if dimensions:
            ref["dimensions"] = list(dimensions)
        for i, line in enumerate(rows):
            m = re.fullmatch(r"\s*" + re.escape(name) + r"\s*=\s*(.*)", line)
            if not m or len(m[1]) > 350:
                continue
            parts = [m[1]]
            # Blank lines do not delimit a total. End only at another assignment or EOF.
            uncertain = False
            for j in range(i + 1, len(rows)):
                extra = rows[j].strip()
                if not extra:
                    continue
                if re.match(r"^\w+\s*=", rows[j]):
                    break
                if len(parts) >= 10 or not extra.startswith(("+", "-", "*", "/")):
                    uncertain = True
                    break
                parts.append(extra)
            expr = " ".join(parts)
            if not re.search(r"(?i)сумма\s*\(", expr):
                continue
            ref.update(line=i + 1, role="conditional")
            if uncertain:
                continue
            try:
                parsed = compile_formula(expr)
            except (ValueError, ArithmeticError, RecursionError):
                continue
            if parsed["grouped"] and all(_identifier(n) for n in parsed["inputs"]):
                ref.update(
                    role="aggregate",
                    expression=parsed["expression"],
                    terms=parsed["inputs"],
                )
                break
        items.append(ref)
    return items
