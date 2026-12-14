#!/usr/bin/env python3
"""Offline integration tests for the FINAL-05 runner and captured-evidence boundary."""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import unittest
from unittest import mock
import urllib.error

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("memeflow_final_run", str(ROOT / "run.py"))
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class FinalRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = runner.load_evidence()

    def test_captured_formula_selection_and_provenance(self):
        document = runner.validate_evidence(copy.deepcopy(self.evidence))
        self.assertEqual(document["selection"]["verdict"], "NO_SELECTION_DELTA")
        self.assertEqual(document["selection"]["free_pick"], document["selection"]["candidate_pick"])
        self.assertFalse(document["selection"]["economic_edge_proven"])
        self.assertFalse(document["raw_payloads_bundled"])
        self.assertEqual(len(document["pools"]), 2)

    def test_default_exact_output_and_zero_network(self):
        expected = (ROOT / "EXPECTED_FRESH_RUN.txt").read_text(encoding="utf-8")
        with mock.patch.object(runner.memeflow, "fetch_json", side_effect=AssertionError("network called")):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(runner.main([]), 0)
        self.assertEqual(output.getvalue(), expected)
        self.assertIn("network_requests=0", output.getvalue())
        self.assertIn("UNIVERSE_SELECTION WITHHELD", output.getvalue())

    def test_live_failure_is_explicit_historical_fallback(self):
        with mock.patch.object(runner.memeflow, "run_live", side_effect=urllib.error.URLError("blocked")):
            with mock.patch.dict(os.environ, {"COINGECKO_API_KEY": "not-a-real-key"}):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(runner.main(["--live"]), 0)
                self.assertNotIn("COINGECKO_API_KEY", os.environ)
        text = output.getvalue()
        self.assertIn("LIVE_UNAVAILABLE", text)
        self.assertIn("FALLBACK CAPTURED-HISTORICAL", text)
        self.assertIn("current_selection=NOT_EMITTED", text)
        self.assertNotIn("live_status=OK", text)

    def test_live_success_never_prints_fallback(self):
        with mock.patch.object(runner.memeflow, "run_live", return_value=0) as live:
            with mock.patch.dict(os.environ, {"COINGECKO_API_KEY": "not-a-real-key"}):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(runner.main(["--live", "--timeout", "1.5"]), 0)
                self.assertNotIn("COINGECKO_API_KEY", os.environ)
        args = live.call_args.args[0]
        self.assertEqual((args.mint, args.pool, args.rpc, args.timeout),
                         (runner.WIF_MINT, runner.WIF_POOL, True, 1.5))
        self.assertIn("mode=live-read-only live_status=OK", output.getvalue())
        self.assertNotIn("FALLBACK", output.getvalue())

    def test_tampered_fee_or_missing_decimal_fails_closed(self):
        tampered = copy.deepcopy(self.evidence)
        tampered["pools"][0]["lp_side_mm_fee_usd"] = "0"
        with self.assertRaisesRegex(ValueError, "fee formula mismatch"):
            runner.validate_evidence(tampered)
        missing = copy.deepcopy(self.evidence)
        missing["pools"][0]["same_slot_gt_volume_in_usd"] = None
        with self.assertRaisesRegex(ValueError, "decimal field unavailable"):
            runner.validate_evidence(missing)
        nonfinite = copy.deepcopy(self.evidence)
        nonfinite["pools"][0]["same_slot_gt_volume_in_usd"] = "NaN"
        with self.assertRaisesRegex(ValueError, "finite and nonnegative"):
            runner.validate_evidence(nonfinite)

    def test_incomplete_or_fake_delta_evidence_fails_closed(self):
        incomplete = copy.deepcopy(self.evidence)
        incomplete["completion"]["matched_analysis_complete"] = False
        with self.assertRaisesRegex(ValueError, "incomplete captured evidence"):
            runner.validate_evidence(incomplete)
        fake = copy.deepcopy(self.evidence)
        fake["selection"]["economic_edge_proven"] = True
        with self.assertRaisesRegex(ValueError, "economic claim boundary"):
            runner.validate_evidence(fake)


if __name__ == "__main__":
    unittest.main()
