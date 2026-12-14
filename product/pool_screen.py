#!/usr/bin/env python3
"""Coverage and refusal adapter for a pool-universe screen.

The published floor module remains unchanged. This adapter refuses unusable identity or required
fields before constructing its snapshot, preserves measured zero, and selects only decided eligible
rows. It has no transport and no venue-specific economics claims.
"""

BASE58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")
REQUIRED_NUMERIC = ("reserve_in_usd", "h24_volume_usd", "h24_transactions", "pool_age_hours")


def identity_problem(address):
    if address is None:
        return "identity is null"
    if not isinstance(address, str):
        return "identity is not a string (%s)" % type(address).__name__
    if not address.strip():
        return "identity is empty or whitespace"
    if address != address.strip():
        return "identity has leading or trailing whitespace"
    if not 32 <= len(address) <= 44:
        return "identity length %d is outside the 32-44 base58 range" % len(address)
    if not set(address) <= BASE58:
        return "identity contains characters outside the base58 alphabet"
    return None


def finite_number(value, integer=False):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value.strip()) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        return None
    if number != number or abs(number) == float("inf") or number < 0:
        return None
    if integer:
        if not number.is_integer():
            return None
        return int(number)
    return number


def validate_pool(pool):
    """Return normalized values/states, or a verdict-free refusal."""
    problem = identity_problem(pool.get("address"))
    if problem:
        return {"status": "REFUSED_IDENTITY", "reason": problem,
                "address": pool.get("address"), "field_states": {}}
    values, states, problems = {}, {}, []
    for field in REQUIRED_NUMERIC:
        value = finite_number(pool.get(field), integer=(field == "h24_transactions"))
        if value is None:
            problems.append(field)
            states[field] = "missing" if pool.get(field) is None else "unusable"
        else:
            values[field] = value
            states[field] = "measured-zero" if value == 0 else "usable"
    venue_price = pool.get("base_token_price_usd")
    if venue_price is not None:
        venue_price = finite_number(venue_price)
        if venue_price is None:
            problems.append("base_token_price_usd")
            states["base_token_price_usd"] = "unusable"
        else:
            states["base_token_price_usd"] = "measured-zero" if venue_price == 0 else "usable"
    else:
        states["base_token_price_usd"] = "missing"
    if problems:
        return {"status": "REFUSED_FIELD", "reason": "required field(s) missing or unusable: " + ", ".join(problems),
                "address": pool["address"], "field_states": states}
    values.update({"address": pool["address"], "dex": str(pool.get("dex") or "unknown"),
                   "base_token_price_usd": venue_price})
    return {"status": "DECIDED", "values": values, "field_states": states}


def coverage(expected_addresses, rows):
    """Identity and decision coverage are separate; neither turns an unresolved row into zero."""
    addresses = [row.get("pool", {}).get("address") if isinstance(row.get("pool", {}).get("address"), str)
                 else repr(row.get("pool", {}).get("address")) for row in rows]
    expected = set(expected_addresses or [])
    missing = sorted(expected - set(addresses)) if expected_addresses is not None else []
    unexpected = sorted(set(addresses) - expected) if expected_addresses is not None else []
    duplicates = sorted({address for address in addresses if addresses.count(address) > 1})
    unresolved = sorted(row["id"] for row in rows if row.get("status") != "DECIDED")
    identity_complete = not missing and not unexpected and not duplicates
    return {"expected_count": len(expected) if expected_addresses is not None else None,
            "row_count": len(rows), "missing_addresses": missing, "unexpected_addresses": unexpected,
            "duplicate_addresses": duplicates, "unresolved_rows": unresolved,
            "identity_coverage_complete": identity_complete,
            "decision_coverage_complete": identity_complete and not unresolved}


def choose(rows, metric):
    """Select on identical decided, final-ELIGIBLE rows; no fallback and no unresolved row."""
    eligible = [row for row in rows if row.get("status") == "DECIDED" and row["record"]["class"] == "ELIGIBLE"]
    if not eligible:
        return None
    keys = {"reserve": lambda row: (row["verdict"].pool.reserve_in_usd, row["verdict"].pool.h24_volume_usd),
            "volume": lambda row: (row["verdict"].pool.h24_volume_usd, row["verdict"].pool.reserve_in_usd)}
    if metric not in keys:
        raise ValueError("unknown selection metric")
    return max(eligible, key=keys[metric])
