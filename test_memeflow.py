#!/usr/bin/env python3
"""Offline synthetic tests for the public candidate. No live endpoint is called."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("memeflow", str(ROOT / "memeflow.py"))
memeflow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(memeflow)


class MemeFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = memeflow.load_controls()
        cls.sr = memeflow.load_module("screener_rule")
        cls.cc = memeflow.load_module("cg_crosscheck")
        cls.ps = memeflow.load_module("pool_screen")
        cls.universe = json.loads((ROOT / "synthetic_universe.json").read_text(encoding="utf-8"))

    def evaluate(self, case):
        return (memeflow.evaluate(case, self.sr, self.cc, self.doc["now_epoch"], True),
                memeflow.evaluate(case, self.sr, self.cc, self.doc["now_epoch"], False))

    def test_sealed_rule_module_identities(self):
        self.assertEqual(hashlib.sha256((ROOT / "product/screener_rule.py").read_bytes()).hexdigest(),
                         "3093a54a0025e7e89ca549214c4a82c848051aee091349e8be6b16c4c1ceab11")
        self.assertEqual(hashlib.sha256((ROOT / "product/cg_crosscheck.py").read_bytes()).hexdigest(),
                         "5895847235a96ef21cf49f2b9e6cb1cf8f0650649fdf1de80a6642e5c3812ed1")

    def test_all_predeclared_synthetic_outcomes(self):
        for case in self.doc["controls"]:
            with self.subTest(case=case["id"]):
                with_ref, _ = self.evaluate(case)
                expected = case["expected"]
                self.assertEqual(with_ref["record"]["class"], expected["class"])
                self.assertEqual(with_ref["cg"]["state"], expected["cg_state"])
                self.assertEqual(with_ref["floor_status"], expected["floor_status"])

    def test_exactly_one_decision_relevant_pair(self):
        changed = []
        for case in self.doc["controls"]:
            with_ref, without_ref = self.evaluate(case)
            if with_ref["record"]["class"] != without_ref["record"]["class"]:
                changed.append(case["id"])
        self.assertEqual(changed, ["SYN-DISAGREE"])

    def test_abstentions_preserve_baseline_class(self):
        for case_id in ["SYN-UNINDEXED", "SYN-STALE", "SYN-FUTURE", "SYN-IMPLAUSIBLE"]:
            case = next(c for c in self.doc["controls"] if c["id"] == case_id)
            with_ref, without_ref = self.evaluate(case)
            self.assertEqual(with_ref["record"]["class"], without_ref["record"]["class"])

    def test_and_of_four_floors(self):
        case = next(c for c in self.doc["controls"] if c["id"] == "SYN-LOW-RESERVE")
        with_ref, _ = self.evaluate(case)
        self.assertFalse(with_ref["verdict"].eligible)
        self.assertEqual(with_ref["record"]["class"], "NOT-ELIGIBLE")

    def test_missing_venue_price_is_not_zero(self):
        pool = dict(self.doc["controls"][0]["pool"], base_token_price_usd=None)
        self.assertIsNone(memeflow.snapshot(pool, self.sr).base_token_price_usd)

    def test_offline_demo_never_calls_transport(self):
        with mock.patch.object(memeflow, "fetch_json", side_effect=AssertionError("network called")):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(memeflow.run_demo(False), 0)
            self.assertIn(memeflow.SYNTHETIC_LABEL, output.getvalue())

    def test_synthetic_live_transport_and_attribution(self):
        mint, pool = "1" * 32, "2" * 32
        now = 1800000000.0
        cg = {mint: {"usd": 1.01, "last_updated_at": int(now) - 30}}
        gt = {"data": {"id": "solana_" + pool,
                       "attributes": {"reserve_in_usd": "20000", "volume_usd": {"h24": "80000"},
                                      "transactions": {"h24": {"buys": 800, "sells": 700}},
                                      "base_token_price_usd": "1.0",
                                      "pool_created_at": "2026-12-11T00:00:00Z"},
                       "relationships": {"base_token": {"data": {"id": "solana_" + mint}},
                                         "dex": {"data": {"id": "synthetic-dex"}}}}}
        args = types.SimpleNamespace(mint=mint, pool=pool, timeout=1, rpc=False)
        with mock.patch.object(memeflow, "fetch_json", side_effect=[(cg, now - 1), (gt, now)]):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(memeflow.run_live(args), 0)
        text = output.getvalue()
        self.assertIn("CORROBORATED", text)
        self.assertIn(memeflow.CG_ATTRIBUTION, text)
        self.assertIn(memeflow.GT_ATTRIBUTION, text)
        self.assertIn("class_changed=false", text)
        self.assertNotIn('"attributes"', text)

    def test_live_identity_mismatch_abstains(self):
        args = types.SimpleNamespace(mint="1" * 32, pool="2" * 32, timeout=1, rpc=False)
        with mock.patch.object(memeflow, "fetch_json", return_value=({}, 1800000000.0)):
            with self.assertRaises((KeyError, RuntimeError)):
                memeflow.run_live(args)

    def test_no_real_observation_labels_in_controls(self):
        raw = json.dumps(self.doc)
        self.assertNotIn("RECEIPTED", raw)
        self.assertNotIn("FOLD", raw)
        self.assertNotIn("WIF", raw)

    def screen_rows(self, doc=None):
        return memeflow.evaluate_universe(doc or self.universe, self.sr, self.cc, self.ps)

    def test_screen_measured_zero_and_verdict_free_refusals(self):
        rows = self.screen_rows()
        by_id = {row["id"]: row for row in rows}
        dormant = by_id["SYN-U-DORMANT"]
        self.assertEqual(dormant["record"]["class"], "NOT-ELIGIBLE")
        self.assertEqual(dormant["field_states"]["h24_volume_usd"], "measured-zero")
        self.assertEqual(dormant["field_states"]["h24_transactions"], "measured-zero")
        for case_id, status in [("SYN-U-BAD-IDENTITY", "REFUSED_IDENTITY"),
                                ("SYN-U-MISSING-VOLUME", "REFUSED_FIELD")]:
            row = by_id[case_id]
            self.assertEqual(row["status"], status)
            self.assertNotIn("verdict", row)
            self.assertNotIn("record", row)
        cov = self.ps.coverage(self.universe["expected_addresses"], rows)
        self.assertFalse(cov["decision_coverage_complete"])
        self.assertEqual(len(cov["unresolved_rows"]), 2)

    def test_screen_selection_metrics_and_no_fallback(self):
        rows = self.screen_rows()[:3]
        self.assertEqual(self.ps.choose(rows, "reserve")["id"], "SYN-U-DEEP")
        self.assertEqual(self.ps.choose(rows, "volume")["id"], "SYN-U-ACTIVE")
        cov = self.ps.coverage(self.universe["expected_addresses"][:3], rows)
        self.assertTrue(cov["decision_coverage_complete"])
        dormant = rows[2:3]
        self.assertIsNone(self.ps.choose(dormant, "reserve"))
        self.assertIsNone(self.ps.choose(dormant, "volume"))

    def test_screen_missing_and_duplicate_coverage(self):
        rows = self.screen_rows()[:2]
        expected = self.universe["expected_addresses"][:2] + ["6" * 32]
        cov = self.ps.coverage(expected, rows)
        self.assertEqual(cov["missing_addresses"], ["6" * 32])
        self.assertFalse(cov["decision_coverage_complete"])
        duplicate = dict(rows[0])
        duplicate["id"] = "SYN-U-DUPLICATE"
        cov = self.ps.coverage(self.universe["expected_addresses"][:2], rows + [duplicate])
        self.assertEqual(cov["duplicate_addresses"], ["1" * 32])
        self.assertFalse(cov["decision_coverage_complete"])

    def test_screen_valid_rows_match_shipped_rule_and_distances(self):
        for case, row in zip(self.universe["pools"][:3], self.screen_rows()[:3]):
            with self.subTest(case=case["id"]):
                shipped = self.sr.evaluate_pool(memeflow.snapshot(case["pool"], self.sr))
                self.assertEqual(row["verdict"].eligible, shipped.eligible)
                self.assertEqual(row["verdict"].distance_reserve, shipped.distance_reserve)
                self.assertEqual(row["verdict"].distance_volume, shipped.distance_volume)
                self.assertEqual(row["verdict"].distance_txns, shipped.distance_txns)
                self.assertEqual(row["verdict"].distance_age, shipped.distance_age)

    def test_offline_screen_never_calls_transport(self):
        args = types.SimpleNamespace(input=None, mint=None, timeout=1)
        with mock.patch.object(memeflow, "fetch_json", side_effect=AssertionError("network called")):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(memeflow.run_screen(args), 0)
        text = output.getvalue()
        self.assertIn("candidate=SYN-U-DEEP", text)
        self.assertIn("baseline_free_h24_volume=SYN-U-ACTIVE", text)
        self.assertIn("UNIVERSE_SELECTION WITHHELD", text)
        self.assertIn("measured-zero", text)
        self.assertIn("REFUSED_IDENTITY", text)
        self.assertIn("REFUSED_FIELD", text)
        self.assertNotIn("RECEIPTED", json.dumps(self.universe))

    def test_synthetic_live_screen_transport_and_page_scope(self):
        mint, pool = "1" * 32, "2" * 32
        now = 1800000000.0
        cg = {mint: {"usd": 1.01, "last_updated_at": int(now) - 30}}
        item = {"id": "solana_" + pool,
                "attributes": {"address": pool, "reserve_in_usd": "20000",
                               "volume_usd": {"h24": "80000"},
                               "transactions": {"h24": {"buys": 800, "sells": 700}},
                               "base_token_price_usd": "1.0", "pool_created_at": "2026-12-11T00:00:00Z"},
                "relationships": {"base_token": {"data": {"id": "solana_" + mint}},
                                  "dex": {"data": {"id": "synthetic-dex"}}}}
        args = types.SimpleNamespace(input=None, mint=mint, timeout=1)
        with mock.patch.object(memeflow, "fetch_json", side_effect=[(cg, now - 1), ({"data": [item]}, now)]):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(memeflow.run_screen(args), 0)
        text = output.getvalue()
        self.assertIn("PAGE_SELECTION candidate=LIVE-000", text)
        self.assertIn("universe_complete=false", text)
        self.assertIn(memeflow.CG_ATTRIBUTION, text)
        self.assertIn(memeflow.GT_ATTRIBUTION, text)

    def test_gt_normalizer_preserves_unavailable_fields(self):
        mint, pool = "1" * 32, "2" * 32
        item = {"attributes": {"address": pool, "reserve_in_usd": "20000", "volume_usd": {},
                               "transactions": {"h24": {"buys": 0, "sells": 0}},
                               "base_token_price_usd": "1.0", "pool_created_at": "2026-12-11T00:00:00Z"},
                "relationships": {"base_token": {"data": {"id": "solana_" + mint}},
                                  "dex": {"data": {"id": "synthetic-dex"}}}}
        case = memeflow.normalize_gt_pool(item, mint, 1800000000.0, {}, self.ps, 0)
        row = self.screen_rows({"now_epoch": 1800000000.0, "pools": [case]})[0]
        self.assertEqual(row["status"], "REFUSED_FIELD")
        self.assertEqual(row["field_states"]["h24_volume_usd"], "missing")
        self.assertEqual(row["field_states"]["h24_transactions"], "measured-zero")
        self.assertNotIn("verdict", row)

    def test_screen_rejects_negative_and_fractional_values(self):
        pool = dict(self.universe["pools"][0]["pool"])
        self.assertEqual(self.ps.validate_pool(dict(pool, h24_volume_usd=-1))["status"], "REFUSED_FIELD")
        self.assertEqual(self.ps.validate_pool(dict(pool, h24_transactions=1.5))["status"], "REFUSED_FIELD")
        zero = self.ps.validate_pool(dict(pool, h24_volume_usd=0, h24_transactions=0))
        self.assertEqual(zero["status"], "DECIDED")
        self.assertEqual(zero["field_states"]["h24_volume_usd"], "measured-zero")


if __name__ == "__main__":
    unittest.main()
