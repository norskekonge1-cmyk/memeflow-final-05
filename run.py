#!/usr/bin/env python3
"""One-command MemeFlow fresh run: captured offline evidence or explicit keyless live reads."""
import argparse
from decimal import Decimal, InvalidOperation
import importlib.util
import http.client
import json
import os
from pathlib import Path
import re
import sys
import types
import urllib.error

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("memeflow_final", str(ROOT / "memeflow.py"))
memeflow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(memeflow)
WIF_MINT, WIF_POOL = memeflow.WIF_MINT, memeflow.WIF_POOL
EXPECTED_ERRORS = (ValueError, KeyError, TypeError, RuntimeError, urllib.error.URLError, OSError,
                   AttributeError, IndexError, ArithmeticError, http.client.HTTPException, RecursionError)


def load_evidence(path=None):
    path = Path(path) if path else ROOT / "evidence/matched_slot.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    return validate_evidence(document)


def decimal_field(value, name):
    if not isinstance(value, str):
        raise ValueError("decimal field unavailable " + name)
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid decimal field " + name) from exc
    if not result.is_finite() or result < 0:
        raise ValueError("decimal field must be finite and nonnegative " + name)
    return result


def validate_evidence(document):
    if document.get("schema") != "memeflow.final_05.captured_evidence.v1":
        raise ValueError("captured evidence schema mismatch")
    if document.get("state") != "CAPTURED_HISTORICAL_NOT_CURRENT":
        raise ValueError("captured evidence must be historical and non-current")
    if document.get("raw_payloads_bundled") is not False:
        raise ValueError("raw-payload disclosure mismatch")
    for key in ("source_result_sha256", "source_prereg_sha256", "source_counterflow_amendment_sha256",
                "source_documented_vault_control_sha256"):
        if not re.fullmatch(r"[0-9a-f]{64}", document.get(key) or ""):
            raise ValueError("invalid source provenance hash " + key)
    if not isinstance(document.get("slot"), int) or not document.get("block_timestamp_utc"):
        raise ValueError("captured slot/time unavailable")
    pools = document.get("pools")
    if not isinstance(pools, list) or len(pools) != 2:
        raise ValueError("captured evidence requires exactly two pools")
    seen = set()
    for pool in pools:
        address = pool.get("address")
        signature = pool.get("tx_hash")
        if not memeflow.valid_address(address) or not signature or signature in seen:
            raise ValueError("invalid or duplicate captured identity")
        seen.add(signature)
        for key in ("gt_frame_sha256", "gt_row_canonical_sha256", "chain_receipt_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", pool.get(key) or ""):
                raise ValueError("invalid pool provenance hash " + key)
        if pool.get("executed_fill") is not True:
            raise ValueError("captured row is not an executed fill")
        amount_in = pool.get("amount_in")
        if not isinstance(amount_in, int) or amount_in <= 0:
            raise ValueError("positive exact amount_in required")
        components = pool.get("components") or {}
        if set(components) != {"mm_fee", "protocol_fee", "limit_order_fee", "host_fee"}:
            raise ValueError("fee components unavailable")
        if any(not isinstance(value, int) or value < 0 for value in components.values()):
            raise ValueError("invalid fee component")
        if sum(components.values()) != pool.get("paired_swap_fee"):
            raise ValueError("fee component sum mismatch")
        volume = decimal_field(pool.get("same_slot_gt_volume_in_usd"), "same_slot_gt_volume_in_usd")
        fee = decimal_field(pool.get("lp_side_mm_fee_usd"), "lp_side_mm_fee_usd")
        expected = Decimal(components["mm_fee"]) / Decimal(amount_in) * volume
        if fee != expected:
            raise ValueError("captured fee formula mismatch")
        vaults = pool.get("documented_vaults") or []
        deltas = [vault.get("delta_raw") for vault in vaults]
        if len(vaults) != 2 or any(not isinstance(value, int) or value == 0 for value in deltas):
            raise ValueError("documented two-sided vault evidence unavailable")
        if not (min(deltas) < 0 < max(deltas)):
            raise ValueError("documented vault directions are not two-sided")
    free = max(pools, key=lambda row: decimal_field(row.get("same_slot_gt_volume_in_usd"),
                                                    "same_slot_gt_volume_in_usd"))["address"]
    candidate = max(pools, key=lambda row: decimal_field(row.get("lp_side_mm_fee_usd"),
                                                         "lp_side_mm_fee_usd"))["address"]
    selection = document.get("selection") or {}
    if selection.get("free_pick") != free or selection.get("candidate_pick") != candidate:
        raise ValueError("frozen selection labels do not match captured values")
    if free != candidate or selection.get("selection_delta") is not False:
        raise ValueError("this bundled example must preserve its predeclared no-delta result")
    if selection.get("verdict") != "NO_SELECTION_DELTA" or selection.get("economic_edge_proven") is not False:
        raise ValueError("invalid economic claim boundary")
    completion = document.get("completion") or {}
    if completion.get("capture_complete") is not True or completion.get("matched_analysis_complete") is not True:
        raise ValueError("incomplete captured evidence cannot be displayed as complete")
    return document


def short(address):
    return address[:8]


def print_evidence(document):
    print("ATTRIBUTION " + document["attribution"]["coingecko"])
    print("ATTRIBUTION " + document["attribution"]["geckoterminal"])
    print("ATTRIBUTION " + document["attribution"]["solana"])
    print("CAPTURED_EVIDENCE slot=%d timestamp=%s class=retrospective-matched-slot current_quote=false" %
          (document["slot"], document["block_timestamp_utc"]))
    for pool in document["pools"]:
        volume = Decimal(pool["same_slot_gt_volume_in_usd"])
        fee = Decimal(pool["lp_side_mm_fee_usd"])
        print("POOL %s fill=EXECUTED volume_usd=%s lp_side_mm_fee_usd=%s" %
              (short(pool["address"]), format(volume, ".10f"), format(fee, ".10f")))
    selection = document["selection"]
    print("SELECTION free=%s candidate=%s verdict=%s economic_edge_proven=false" %
          (short(selection["free_pick"]), short(selection["candidate_pick"]), selection["verdict"]))
    print("PROVENANCE source_result_sha256=%s raw_payloads_bundled=false" % document["source_result_sha256"])
    print("LIMITS historical gross pool-level fees only; not a quote, LP payout, yield, net profit or better-pool proof.")


def run_offline():
    print("MEMEFLOW FINAL-05 — read-only Solana LP evidence agent")
    print("MODE CAPTURED-OFFLINE network_requests=0 current_market_decision=NOT_ATTEMPTED")
    print_evidence(load_evidence())
    memeflow.run_demo(False)
    memeflow.run_screen(types.SimpleNamespace(input=None, mint=None, timeout=1))
    print("FRESH RUN COMPLETE mode=captured-offline network_requests=0 historical_selection_delta=false "
          "current_selection=NOT_EMITTED")
    return 0


def run_live(timeout):
    print("MEMEFLOW FINAL-05 — read-only Solana LP evidence agent")
    print("MODE LIVE-READ-ONLY keyless=true request_budget=3 retries=0 raw_responses_saved=false")
    os.environ.pop("COINGECKO_API_KEY", None)
    args = types.SimpleNamespace(mint=WIF_MINT, pool=WIF_POOL, rpc=True, timeout=timeout)
    try:
        status = memeflow.run_live(args)
        if type(status) is not int or status != 0:
            raise memeflow.LiveUnavailable("INCOMPLETE_LIVE_RESULT")
    except EXPECTED_ERRORS as exc:
        reason = memeflow.unavailable_reason(exc)
        print("LIVE_UNAVAILABLE reason=" + reason)
        print("FALLBACK CAPTURED-HISTORICAL current_decision=NOT_EMITTED")
        print_evidence(load_evidence())
        print("FRESH RUN COMPLETE mode=captured-fallback live_status=UNAVAILABLE request_budget=3 "
              "retries=0 current_selection=NOT_EMITTED")
        return 0
    print("FRESH RUN COMPLETE mode=live-read-only live_status=OK request_budget=3 retries=0 "
          "current_quote=false current_selection=NOT_EMITTED economic_edge_proven=false")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="explicit bounded keyless CoinGecko/GeckoTerminal + Solana reads")
    parser.add_argument("--timeout", type=float, default=30.0, help="per-request timeout, 1–30 seconds")
    args = parser.parse_args(argv)
    if not 1.0 <= args.timeout <= 30.0:
        parser.error("--timeout must be between 1 and 30 seconds")
    try:
        return run_live(args.timeout) if args.live else run_offline()
    except EXPECTED_ERRORS as exc:
        print("ABSTAIN: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
