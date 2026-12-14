#!/usr/bin/env python3
"""R4 cross-check v2 -- patch to the R3 state machine, driven by review MF-HAIKU-001.

Bounded patch; the sealed R3 rule and results stand unchanged (R3/ files are receipts). Four
separate label classes, verified against the frozen R4 rule (R4/RULE_FROZEN_R4.md @ 8f00ca9):
  no-reference            -> UNAVAILABLE / venue-price-missing | unindexed | reference-call-failed
  stale-or-broken-ref     -> STALE / stale-reference | future-dated-reference
  real-disagreement       -> DISAGREEMENT (0.1 < r < 10, not power-of-ten-shaped) -> PRICE-DISPUTED
  reference-unusable      -> REFERENCE-UNUSABLE (decimal/asset-mapping suspected) -> verdict UNCHANGED
Adapter failure never faults the venue: REFERENCE-UNUSABLE and unavailable states never produce
PRICE-DISPUTED. Pure functions; no network. Private training case; read-only, keyless.
"""

import math

THRESHOLD = 0.05            # t (unchanged from R3)
STALE_AFTER_S = 3600        # 60 min
FUTURE_TOLERANCE_S = 300    # 5 min clock jitter tolerated
IMPLAUSIBLE_RATIO = 10.0    # r >= 10 or r <= 0.1 is not a market disagreement
POWER_OF_TEN_TOL = 0.18     # |log10(r) - round(log10(r))| within this AND the integer >= 1


def _looks_like_decimal_scale(r):
    """True when r sits near a power of ten >= 10 (or its inverse): the signature of a
    decimal/scale error, not of two markets disagreeing about a price."""
    lr = math.log10(r)
    near = round(lr)
    return abs(lr - near) <= POWER_OF_TEN_TOL and abs(near) >= 1


def crosscheck_price_v2(cg_price, cg_updated_at, venue_price, now_epoch,
                        t=THRESHOLD):
    """Returns {"state", "reason", "divergence", "ratio", "accept_reserve_floor", "label_class"}."""
    def out(state, reason, divergence=None, ratio=None, accept=False, label=None):
        return {"state": state, "reason": reason, "divergence": divergence, "ratio": ratio,
                "accept_reserve_floor": accept, "label_class": label}

    if cg_price is None:
        # reason is supplied by the caller's observation note; two distinct causes, never conflated
        return out("UNAVAILABLE", "unindexed-or-call-failed", label="no-reference")
    if venue_price is None:
        return out("UNAVAILABLE", "venue-price-missing", label="no-reference")
    if cg_updated_at is not None:
        age = now_epoch - cg_updated_at
        if age > STALE_AFTER_S:
            return out("STALE", "stale-reference", label="stale-or-broken-reference")
        if age < -FUTURE_TOLERANCE_S:
            return out("STALE", "future-dated-reference", label="stale-or-broken-reference")
    ratio = cg_price / venue_price
    divergence = abs(ratio - 1.0)
    if ratio >= IMPLAUSIBLE_RATIO or ratio <= 1.0 / IMPLAUSIBLE_RATIO or _looks_like_decimal_scale(ratio):
        return out("REFERENCE-UNUSABLE",
                   "implausible-divergence: decimal/asset-mapping suspected",
                   divergence=divergence, ratio=ratio, label="reference-unusable")
    if divergence <= t:
        return out("CORROBORATED", "divergence<=%.2f" % t, divergence=divergence, ratio=ratio,
                   accept=True, label="corroborated")
    return out("DISAGREEMENT", "divergence>%.2f" % t, divergence=divergence, ratio=ratio,
               label="real-disagreement")


def apply_to_verdict_v2(verdict, obs, now_epoch):
    """Same verdict-mapping contract as R3 v1, with the four separated label classes.
    CORROBORATED -> unchanged (+ corroborated label); DISAGREEMENT -> PRICE-DISPUTED;
    UNAVAILABLE/STALE/REFERENCE-UNUSABLE -> verdict class UNCHANGED (+ uncorroborated label
    naming the cause). Adapter failure never faults the venue."""
    out = dict(verdict)
    cc = crosscheck_price_v2(obs.get("price_usd"), obs.get("updated_at"),
                             verdict.get("venue_price"), now_epoch)
    if cc["state"] == "UNAVAILABLE" and cc["reason"] == "unindexed-or-call-failed":
        cause = "unindexed" if (obs.get("price_usd") is None and not (obs.get("note") or "").startswith("call failed")) \
            else "reference-call-failed"
        cc["reason"] = cause
    out["cg"] = cc
    if cc["state"] == "CORROBORATED" and out.get("class") == "ELIGIBLE":
        out["label"] = ("price-corroborated (CoinGecko main API, divergence %.2f%%)"
                        % (cc["divergence"] * 100))
    elif cc["state"] == "DISAGREEMENT" and out.get("class") == "ELIGIBLE":
        out["class"] = "PRICE-DISPUTED"
        out["label"] = ("price-disputed: CoinGecko %.3f%% from the venue price the reserve is "
                        "derived from; price-derived reserve not accepted" % (cc["divergence"] * 100))
    elif cc["state"] == "REFERENCE-UNUSABLE":
        out["label"] = ("price-uncorroborated (reference unusable: divergence %.0fx suggests "
                        "decimal/asset-mapping error, not a venue disagreement; verdict unchanged)"
                        % cc["ratio"])
    elif cc["state"] == "UNAVAILABLE":
        out["label"] = "price-uncorroborated (%s)" % (obs.get("note") or cc["reason"])
    else:
        out["label"] = "price-uncorroborated (%s)" % cc["reason"]
    return out


def verdict_line_v2(rec):
    base = "%s %s (%s, reserve_usd %s)" % (rec["class"], rec["pool"]["address"],
                                           rec["pool"]["dex"], rec["pool"]["reserve_usd"])
    return base + (" | " + rec["label"] if rec.get("label") else "")