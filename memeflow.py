#!/usr/bin/env python3
"""MemeFlow public candidate: synthetic offline controls + explicit user-side live refetch."""
import argparse
import base64
import calendar
import datetime as dt
import importlib.util
import math
import http.client
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
SYNTHETIC_LABEL = "SYNTHETIC CONTROL — no CoinGecko/GeckoTerminal observations; not market evidence."
CG_ATTRIBUTION = "Powered by CoinGecko — https://www.coingecko.com/en/api/"
GT_ATTRIBUTION = "On-chain data provided by GeckoTerminal — https://www.geckoterminal.com"
BASE58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")


def load_module(name):
    path = ROOT / "product" / (name + ".py")
    spec = importlib.util.spec_from_file_location("memeflow_" + name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_controls():
    doc = json.loads((ROOT / "synthetic_controls.json").read_text(encoding="utf-8"))
    if doc.get("label") != SYNTHETIC_LABEL or not doc.get("controls"):
        raise ValueError("synthetic control label or cases missing")
    return doc


def snapshot(pool, sr):
    return sr.PoolSnapshot(
        address=pool["address"], dex=pool["dex"],
        reserve_in_usd=float(pool["reserve_in_usd"]),
        h24_volume_usd=float(pool["h24_volume_usd"]),
        h24_transactions=int(pool["h24_transactions"]),
        base_token_price_usd=(None if pool.get("base_token_price_usd") is None
                              else float(pool["base_token_price_usd"])),
        pool_age_hours=float(pool["pool_age_hours"]))


def reason_slug(cg):
    if cg.get("state") in ("DISAGREEMENT", "CORROBORATED") and cg.get("divergence") is not None:
        return "divergence-%.3f%%" % (cg["divergence"] * 100)
    return (cg.get("reason") or "").split(":")[0].strip()


def evaluate(case, sr, cc, now_epoch, attempt_reference=True):
    snap = snapshot(case["pool"], sr)
    verdict = sr.evaluate_pool(snap)
    base_class = "ELIGIBLE" if verdict.eligible else "NOT-ELIGIBLE"
    if attempt_reference:
        record = cc.apply_to_verdict_v2(
            {"class": base_class,
             "pool": {"address": snap.address, "dex": snap.dex, "reserve_usd": snap.reserve_in_usd},
             "venue_price": snap.base_token_price_usd},
            case.get("cg_observation") or {}, now_epoch)
    else:
        record = {"class": base_class,
                  "cg": {"state": "UNAVAILABLE", "reason": "no-reference", "divergence": None,
                         "ratio": None, "label_class": "no-reference"},
                  "label": "price-uncorroborated (no-reference: the reference was never attempted)"}
    cg = record["cg"]
    floor_status = "not-accepted" if (not verdict.eligible or cg["state"] == "DISAGREEMENT") else "accepted"
    return {"verdict": verdict, "record": record, "cg": cg, "floor_status": floor_status,
            "reason": reason_slug(cg)}


def line_for(case_id, evaluated, sr, evidence):
    v = evaluated["verdict"]
    return sr.format_verdict_line(case_id, v, evaluated["record"]["class"], evaluated["cg"]["state"],
                                  evaluated["reason"], evaluated["floor_status"], evidence)


def run_demo(ablation=False):
    doc = load_controls()
    sr, cc = load_module("screener_rule"), load_module("cg_crosscheck")
    print(SYNTHETIC_LABEL)
    changed = []
    for case in doc["controls"]:
        with_ref = evaluate(case, sr, cc, doc["now_epoch"], True)
        without_ref = evaluate(case, sr, cc, doc["now_epoch"], False)
        evidence = "fixture:CONSTRUCTED,pool:CONSTRUCTED,cg:CONSTRUCTED"
        if ablation:
            class_changed = with_ref["record"]["class"] != without_ref["record"]["class"]
            if class_changed:
                changed.append(case["id"])
            print("%s: with=%s/%s/%s without=%s/%s/%s class_changed=%s" %
                  (case["id"], with_ref["record"]["class"], with_ref["cg"]["state"], with_ref["reason"],
                   without_ref["record"]["class"], without_ref["cg"]["state"], without_ref["reason"],
                   str(class_changed).lower()))
        else:
            print(line_for(case["id"], with_ref, sr, evidence))
    if ablation:
        print("ABLATION SUMMARY decision-relevant=" + ",".join(changed))
    print("LIMITS synthetic mechanics only; no market observation, LP income, yield, recurrence or better-pool claim.")
    return 0


def valid_address(value):
    return isinstance(value, str) and 32 <= len(value) <= 44 and set(value) <= BASE58


class LiveUnavailable(RuntimeError):
    """Safe, fixed reason codes. Never include response bodies or device details."""


def unavailable_reason(exc):
    if isinstance(exc, LiveUnavailable):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        return "HTTP_%s" % exc.code
    return type(exc).__name__


def read_json(request, timeout):
    if not 1 <= timeout <= 30:
        raise LiveUnavailable("TIMEOUT_OUT_OF_RANGE")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise LiveUnavailable("HTTP_%s" % response.status)
        if hasattr(response, "geturl") and response.geturl() != request.full_url:
            raise LiveUnavailable("REDIRECTED_SOURCE")
        raw = response.read(2000001)
    if len(raw) > 2000000:
        raise LiveUnavailable("RESPONSE_TOO_LARGE")
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict):
        raise LiveUnavailable("BAD_RESPONSE_SHAPE")
    return doc, time.time()


def fetch_json(url, timeout, coingecko=False):
    headers = {"User-Agent": "memeflow-public/1.0", "Accept": "application/json"}
    key = os.environ.get("COINGECKO_API_KEY") if coingecko else None
    if key:
        headers["x-cg-demo-api-key"] = key
    request = urllib.request.Request(url, headers=headers)
    return read_json(request, timeout)


WIF_MINT = "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm"
WIF_POOL = "EP2ib6dYdEeqD8MfE2ezHCxX3kP3K2eLKkirfPm5eyMx"
WSOL_MINT = "So11111111111111111111111111111111111111112"
RAYDIUM_V4 = "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8"


def utc(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def checked_reference(doc, mint, received_at, cc):
    hit = doc.get(mint) if isinstance(doc, dict) else None
    if not isinstance(hit, dict):
        raise LiveUnavailable("CG_MINT_UNAVAILABLE")
    price, updated = hit.get("usd"), hit.get("last_updated_at")
    if type(price) not in (int, float) or not math.isfinite(price) or price <= 0:
        raise LiveUnavailable("CG_PRICE_UNAVAILABLE")
    if type(updated) is not int or updated <= 0:
        raise LiveUnavailable("CG_TIMESTAMP_UNAVAILABLE")
    age = received_at - updated
    if age > cc.STALE_AFTER_S:
        raise LiveUnavailable("CG_STALE")
    if age < -cc.FUTURE_TOLERANCE_S:
        raise LiveUnavailable("CG_FUTURE_DATED")
    return {"checked": True, "price_usd": price, "updated_at": updated, "note": None}


def mint_bytes(mint):
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    if not valid_address(mint):
        raise LiveUnavailable("INVALID_MINT")
    n = 0
    for char in mint:
        n = 58 * n + alphabet.index(char)
    raw = bytes(len(mint) - len(mint.lstrip("1"))) + n.to_bytes((n.bit_length() + 7) // 8, "big")
    if len(raw) != 32:
        raise LiveUnavailable("INVALID_MINT_LENGTH")
    return raw


def rpc_account(pool, timeout, base_mint, quote_mint):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo",
                       "params": [pool, {"encoding": "base64", "commitment": "finalized"}]}).encode("ascii")
    request = urllib.request.Request("https://api.mainnet-beta.solana.com", data=body,
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "memeflow-public/1.0"})
    doc, received_at = read_json(request, timeout)
    if (doc.get("jsonrpc") != "2.0" or type(doc.get("id")) is not int or doc["id"] != 1
            or "error" in doc or not isinstance(doc.get("result"), dict)):
        raise LiveUnavailable("RPC_INVALID_RESPONSE")
    result = doc["result"]
    context, account = result.get("context"), result.get("value")
    slot = context.get("slot") if isinstance(context, dict) else None
    if type(slot) is not int or slot <= 0 or slot >= 2**64:
        raise LiveUnavailable("RPC_SLOT_UNAVAILABLE")
    if not isinstance(account, dict) or account.get("executable") is not False:
        raise LiveUnavailable("RPC_ACCOUNT_UNAVAILABLE")
    if account.get("owner") != RAYDIUM_V4:
        raise LiveUnavailable("RPC_OWNER_MISMATCH")
    encoded = account.get("data")
    if (not isinstance(encoded, list) or len(encoded) != 2 or encoded[1] != "base64"
            or not isinstance(encoded[0], str)):
        raise LiveUnavailable("RPC_INVALID_ACCOUNT_DATA")
    raw = base64.b64decode(encoded[0], validate=True)
    if len(raw) != 752 or account.get("space", 752) != 752:
        raise LiveUnavailable("RPC_INVALID_ACCOUNT_SIZE")
    # Raydium SDK v1 src/liquidity/layout.ts LIQUIDITY_STATE_LAYOUT_V4.
    if raw[400:432] != mint_bytes(base_mint) or raw[432:464] != mint_bytes(quote_mint):
        raise LiveUnavailable("RPC_MINT_MISMATCH")
    return {"slot": slot, "received_at": received_at, "owner": account["owner"],
            "data_bytes": len(raw), "base_mint": base_mint, "quote_mint": quote_mint}


def run_live(args):
    if not valid_address(args.mint) or not valid_address(args.pool):
        raise ValueError("mint and pool must be valid base58 Solana addresses")
    sr, cc, ps = (load_module(n) for n in ("screener_rule", "cg_crosscheck", "pool_screen"))
    query = urllib.parse.urlencode({"contract_addresses": args.mint, "vs_currencies": "usd",
                                    "include_last_updated_at": "true"})
    cg_url = "https://api.coingecko.com/api/v3/simple/token_price/solana?" + query
    gt_url = "https://api.geckoterminal.com/api/v2/networks/solana/pools/" + args.pool
    cg_doc, cg_at = fetch_json(cg_url, args.timeout, coingecko=True)
    reference = checked_reference(cg_doc, args.mint, cg_at, cc)
    gt_doc, gt_at = fetch_json(gt_url, args.timeout)
    if abs(cg_at - gt_at) > 300:
        raise LiveUnavailable("UNPAIRED_RESPONSES")
    data = gt_doc["data"]
    attrs, rel = data["attributes"], data["relationships"]
    if (data["id"] != "solana_" + args.pool or data.get("type", "pool") != "pool"
            or attrs.get("address", None if args.rpc else args.pool) != args.pool
            or rel["base_token"]["data"]["id"] != "solana_" + args.mint):
        raise LiveUnavailable("GT_POOL_OR_MINT_MISMATCH")
    if args.rpc:
        quote_id = rel["quote_token"]["data"]["id"]
        if (rel["dex"]["data"]["id"] != "raydium" or not isinstance(quote_id, str)
                or not quote_id.startswith("solana_")):
            raise LiveUnavailable("GT_DEX_OR_QUOTE_MISMATCH")
        quote = quote_id[len("solana_"):]
        if args.pool == WIF_POOL and (args.mint != WIF_MINT or quote != WSOL_MINT):
            raise LiveUnavailable("GT_WIF_PAIR_MISMATCH")
        if quote == args.mint or not valid_address(quote):
            raise LiveUnavailable("GT_QUOTE_MINT_UNAVAILABLE")
    # A missing address is allowed only for the legacy no-RPC transport fixture.
    item = dict(data, attributes=dict(attrs, address=args.pool))
    case = normalize_gt_pool(item, args.mint, gt_at, reference, ps, 0)
    validated = ps.validate_pool(case["pool"])
    if validated["status"] != "DECIDED" or not validated["values"]["base_token_price_usd"]:
        raise LiveUnavailable("GT_REQUIRED_FIELDS_UNAVAILABLE")
    case["pool"] = validated["values"]
    with_ref = evaluate(case, sr, cc, gt_at, True)
    without_ref = evaluate(case, sr, cc, gt_at, False)
    if with_ref["cg"]["state"] not in ("CORROBORATED", "DISAGREEMENT"):
        raise LiveUnavailable("CG_" + with_ref["cg"]["state"])
    account = rpc_account(args.pool, args.timeout, args.mint, quote) if args.rpc else None
    if account:
        live_at = account["received_at"]
        if max(cg_at, gt_at, live_at) - min(cg_at, gt_at, live_at) > 300:
            raise LiveUnavailable("UNPAIRED_RESPONSES")
        checked_reference(cg_doc, args.mint, live_at, cc)
    print("ATTRIBUTION " + CG_ATTRIBUTION)
    print("ATTRIBUTION " + GT_ATTRIBUTION)
    print("COINGECKO mint=%s usd=%s last_updated_at=%s updated_utc=%s received_utc=%s" %
          (args.mint, reference["price_usd"], reference["updated_at"],
           utc(reference["updated_at"]), utc(cg_at)))
    print("GECKOTERMINAL pool=%s base_usd=%s received_utc=%s price_as_of=UNKNOWN" %
          (args.pool, attrs["base_token_price_usd"], utc(gt_at)))
    if account:
        print("SOLANA_RPC owner=%s executable=false data_bytes=%d slot=%d commitment=finalized "
              "base_mint=%s quote_mint=%s received_utc=%s slot_time=UNKNOWN" %
              (account["owner"], account["data_bytes"], account["slot"], account["base_mint"],
               account["quote_mint"], utc(account["received_at"])))
    print(line_for("LIVE-CURRENT", with_ref, sr, "mint:OBSERVED,pool:OBSERVED,cg:OBSERVED"))
    print("PAIR with=%s without=%s class_changed=%s" %
          (with_ref["record"]["class"], without_ref["record"]["class"],
           str(with_ref["record"]["class"] != without_ref["record"]["class"]).lower()))
    print("LIMITS sequential refetch; not same-slot prices or an executable quote; no LP-income "
          "or better-pool claim. Raw responses are not saved.")
    return 0


def evaluate_universe(doc, sr, cc, ps):
    rows = []
    for index, case in enumerate(doc.get("pools") or []):
        pool = case.get("pool") or {}
        checked = ps.validate_pool(pool)
        row = {"id": case.get("id") or ("POOL-%03d" % index), "pool": pool,
               "status": checked["status"], "field_states": checked.get("field_states") or {}}
        if case.get("forced_refusal"):
            row.update({"status": "REFUSED_IDENTITY", "reason": case["forced_refusal"]})
        elif checked["status"] == "DECIDED":
            normalized = dict(case)
            normalized["pool"] = checked["values"]
            row.update(evaluate(normalized, sr, cc, doc["now_epoch"], True))
        else:
            row["reason"] = checked["reason"]
        rows.append(row)
    return rows


def selection_name(row):
    return row["id"] if row is not None else "NONE"


def print_universe(rows, cov, ps, fixed_universe, scope):
    sr = load_module("screener_rule")
    for row in rows:
        if row["status"] == "DECIDED":
            evidence = "fixture:CONSTRUCTED,pool:CONSTRUCTED,cg:CONSTRUCTED" if scope == "synthetic" \
                else "mint:OBSERVED,pool:OBSERVED,cg:OBSERVED"
            print("SCREEN " + line_for(row["id"], row, sr, evidence) +
                  " | field_states=" + json.dumps(row["field_states"], sort_keys=True))
        else:
            print("SCREEN %s | status=%s | decision=REFUSED | reason=%s | field_states=%s" %
                  (row["id"], row["status"], row["reason"], json.dumps(row["field_states"], sort_keys=True)))
    candidate, baseline = ps.choose(rows, "reserve"), ps.choose(rows, "volume")
    print("SELECTION candidate=%s baseline_free_h24_volume=%s scope=decided-eligible-rows selection_delta=%s" %
          (selection_name(candidate), selection_name(baseline), str(candidate != baseline).lower()))
    print("COVERAGE scope=%s rows=%d decided=%d unresolved=%d identity_complete=%s decision_complete=%s missing=%d duplicate=%d" %
          (scope, len(rows), sum(r["status"] == "DECIDED" for r in rows), len(cov["unresolved_rows"]),
           str(cov["identity_coverage_complete"]).lower(), str(cov["decision_coverage_complete"]).lower(),
           len(cov["missing_addresses"]), len(cov["duplicate_addresses"])))
    if not fixed_universe:
        print("PAGE_SELECTION candidate=%s universe_complete=false scope=token-pools-page-1-only" % selection_name(candidate))
    elif cov["decision_coverage_complete"]:
        print("UNIVERSE_SELECTION candidate=%s baseline_free_h24_volume=%s" %
              (selection_name(candidate), selection_name(baseline)))
    else:
        print("UNIVERSE_SELECTION WITHHELD coverage-incomplete; unresolved or non-unique identities are not zero")


def normalize_gt_pool(item, mint, observed_at, cg_observation, ps, index):
    attrs = item.get("attributes") or {}
    rel = item.get("relationships") or {}
    tx = (attrs.get("transactions") or {}).get("h24") or {}
    buys = ps.finite_number(tx.get("buys"), integer=True)
    sells = ps.finite_number(tx.get("sells"), integer=True)
    total = None if buys is None or sells is None else buys + sells
    try:
        created = calendar.timegm(time.strptime(attrs.get("pool_created_at"), "%Y-%m-%dT%H:%M:%SZ"))
        age = (observed_at - created) / 3600.0
    except (TypeError, ValueError, OverflowError):
        age = None
    base_id = (((rel.get("base_token") or {}).get("data") or {}).get("id") or "")
    base_mint = mint if base_id == "solana_" + mint else None
    address = attrs.get("address")
    case = {"id": "LIVE-%03d" % index,
            "pool": {"address": address,
                     "dex": ((((rel.get("dex") or {}).get("data") or {}).get("id") or "unknown").split("_")[-1]),
                     "reserve_in_usd": attrs.get("reserve_in_usd"),
                     "h24_volume_usd": (attrs.get("volume_usd") or {}).get("h24"),
                     "h24_transactions": total,
                     "base_token_price_usd": attrs.get("base_token_price_usd"),
                     "pool_age_hours": age},
            "cg_observation": cg_observation}
    if base_mint != mint or ("id" in item and item["id"] != "solana_" + str(address)):
        case["forced_refusal"] = "requested mint is not the pool's base-token identity"
    return case


def run_screen(args):
    ps = load_module("pool_screen")
    if args.input and args.mint:
        raise ValueError("screen accepts either --input or --mint, not both")
    fixed_universe, scope = True, "synthetic"
    if args.mint:
        if not valid_address(args.mint):
            raise ValueError("mint must be a valid base58 Solana address")
        query = urllib.parse.urlencode({"contract_addresses": args.mint, "vs_currencies": "usd",
                                        "include_last_updated_at": "true"})
        cg_url = "https://api.coingecko.com/api/v3/simple/token_price/solana?" + query
        gt_url = ("https://api.geckoterminal.com/api/v2/networks/solana/tokens/" +
                  urllib.parse.quote(args.mint) + "/pools?page=1")
        cg_doc, cg_at = fetch_json(cg_url, args.timeout, coingecko=True)
        gt_doc, gt_at = fetch_json(gt_url, args.timeout)
        if abs(cg_at - gt_at) > 300:
            raise RuntimeError("paired responses exceed 300 seconds")
        observation = checked_reference(cg_doc, args.mint, gt_at, load_module("cg_crosscheck"))
        entries = gt_doc.get("data") if isinstance(gt_doc, dict) else None
        if not isinstance(entries, list):
            raise RuntimeError("token-pools response has no data list")
        doc = {"now_epoch": gt_at,
               "pools": [normalize_gt_pool(item, args.mint, gt_at, observation, ps, index)
                         for index, item in enumerate(entries)]}
        expected = None
        fixed_universe, scope = False, "geckoterminal-token-pools-page-1"
        print("ATTRIBUTION " + CG_ATTRIBUTION)
        print("ATTRIBUTION " + GT_ATTRIBUTION)
    else:
        path = Path(args.input) if args.input else ROOT / "synthetic_universe.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("schema") != "memeflow.public.synthetic_universe.v1" or doc.get("label") != SYNTHETIC_LABEL:
            raise ValueError("synthetic universe label or schema missing")
        expected = doc.get("expected_addresses")
        if not isinstance(expected, list):
            raise ValueError("expected_addresses must be a list")
        print(SYNTHETIC_LABEL)
    sr, cc = load_module("screener_rule"), load_module("cg_crosscheck")
    rows = evaluate_universe(doc, sr, cc, ps)
    cov = ps.coverage(expected, rows)
    print_universe(rows, cov, ps, fixed_universe, scope)
    print("LIMITS selection mechanics and current aggregate coverage only; no LP-income, yield, recurrence, "
          "same-window fee share or better-pool claim.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="offline synthetic controls; no network")
    demo.add_argument("--ablation", action="store_true")
    live = sub.add_parser("live", help="explicit current user-side refetch; no raw response files")
    live.add_argument("--mint", required=True)
    live.add_argument("--pool", required=True)
    live.add_argument("--rpc", action="store_true", help="also read the pool account through public Solana RPC")
    live.add_argument("--timeout", type=float, default=30.0)
    screen = sub.add_parser("screen", help="offline synthetic universe, or explicit --mint page-1 refetch")
    screen.add_argument("--input", help="labeled synthetic universe JSON; defaults to bundled controls")
    screen.add_argument("--mint", help="explicit live token-pools page-1 and CoinGecko reference reads")
    screen.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    try:
        if args.command == "demo":
            return run_demo(args.ablation)
        if args.command == "screen":
            return run_screen(args)
        return run_live(args)
    except (ValueError, KeyError, TypeError, RuntimeError, urllib.error.URLError, OSError,
            AttributeError, IndexError, ArithmeticError, http.client.HTTPException, RecursionError) as exc:
        print("ABSTAIN: " + unavailable_reason(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
