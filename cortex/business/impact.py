"""Decision exposure for an explicitly keyed cohort, never an estimate of profit or loss."""

from decimal import Context, Decimal, localcontext

from cortex.business.catalog import require, text
from cortex.business.formulas import _decimal, _text


def unpack(rows: list[dict], exposure_unit):
    """Keep the weight with its object. Reject ambiguous units, duplicates and partial weights."""
    if exposure_unit is None:
        return rows, None
    unit = text(exposure_unit, 40)
    require(type(rows) is list and 1 <= len(rows) <= 500, "Expected 1 to 500 cases")
    inputs, weights, keys = [], [], set()
    for case in rows:
        if not isinstance(case, dict) or set(case) != {"key", "weight", "inputs"}:
            raise ValueError("Each case needs a unique opaque key, weight and inputs")
        key = text(case["key"], 80)
        require(key not in keys, "Duplicate case key; aggregate to the declared grain first")
        keys.add(key)
        weight = _decimal(case["weight"])
        require(weight >= 0, "Exposure must be non-negative")
        weights.append(weight)
        inputs.append(case["inputs"])
    return inputs, (unit, weights)


def movement(outcomes, limit, exposure):
    """Count both directions, including switches that cancel in the net result."""
    buckets = {k: 0 for k in ('below', 'entered', 'exited', 'above', 'unknown')}
    weighted = dict.fromkeys(buckets, Decimal(0))
    # Inputs have at most 36 digits and adjusted exponents -36..35. Allow alignment
    # of the smallest fractional digit and a carry for up to 500 non-negative weights.
    with localcontext(Context(prec=120)):
        for i, pair in enumerate(outcomes):
            if pair is None:
                group = 'unknown'
            else:
                a, b = pair
                group = ('above' if b >= limit else 'exited') if a >= limit else (
                    'entered' if b >= limit else 'below'
                )
            buckets[group] += 1
            if exposure:
                weighted[group] += exposure[1][i]
        result: dict = dict(threshold=_text(limit), predicate='>=', counts=buckets,
                      net=buckets['entered'] - buckets['exited'])
        if exposure:
            total = sum(weighted.values(), Decimal(0))
            result['exposure'] = dict(
                unit=exposure[0], total=_text(total), compared=_text(total - weighted['unknown']),
                switched=_text(weighted['entered'] + weighted['exited']),
                **{k: _text(v) for k, v in weighted.items()},
            )
    return result
