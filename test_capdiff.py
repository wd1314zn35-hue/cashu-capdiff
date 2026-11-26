"""Exercise the offline CLI, including malformed snapshots and ambiguous policy."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from capdiff import amount_status, read_operation


ROOT = Path(__file__).resolve().parent


def snapshot(rows, disabled=False):
    return {"nuts": {"4": {"disabled": disabled, "methods": rows}}}


def row(low=1, high=100, method="bolt11", unit="sat"):
    return {"method": method, "unit": unit, "min_amount": low, "max_amount": high}


class CliTests(unittest.TestCase):
    def run_files(self, before, after, *extra):
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for name, value in (("old", before), ("new", after)):
                path = Path(directory) / (name + ".json")
                path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
                paths.append(str(path))
            return subprocess.run([sys.executable, str(ROOT / "capdiff.py"), *paths, *extra],
                                  capture_output=True, encoding="utf-8", check=False)

    def report(self, before, after, code, *extra):
        proc = self.run_files(before, after, "--format", "json", *extra)
        self.assertEqual(proc.returncode, code, proc.stderr)
        return json.loads(proc.stdout)

    def test_example_text_and_json(self):
        old, new = [json.loads((ROOT / "examples" / f"{n}.json").read_text())
                    for n in ("before", "after")]
        report = self.report(old, new, 1, "--probe", "bolt11:sat:50001")
        self.assertEqual(report["identity"], "unverified")
        mint, melt = report["operations"]
        self.assertTrue(melt["disabled"]["after"])
        for op, after_state in ((mint, "above_max"), (melt, "disabled")):
            route = next(r for r in op["routes"] if (r["method"], r["unit"]) == ("bolt11", "sat"))
            probe = next(p for p in route["probes"] if p["amount"] == 50001)
            self.assertEqual(probe["after"], after_state)
        self.assertIn("NUT-05 melt", self.run_files(old, new).stdout)

    def test_absent_nut_or_list_does_not_remove_pair(self):
        first = snapshot([row()])
        for second in ({}, {"nuts": {"4": {"disabled": False}}}):
            op = self.report(first, second, 1)["operations"][0]
            self.assertFalse(op["method_list_known"]["after"])
            self.assertEqual(op["routes"][0]["after"], {"listing": "unknown"})

    def test_explicit_empty_list_does_remove_pair(self):
        r = self.report(snapshot([row()]), snapshot([]), 1)["operations"][0]["routes"][0]
        self.assertEqual(r["after"]["listing"], "not_advertised")
        self.assertIn("not_advertised", [p["after"] for p in r["probes"]])

    def test_missing_limit_has_no_implied_unbounded_value(self):
        partial = snapshot([{"method": "bolt11", "unit": "sat", "min_amount": 5}])
        explicit_null = snapshot([row(5, None)])
        op = self.report(partial, explicit_null, 0, "--probe", "bolt11:sat:4",
                         "--probe", "bolt11:sat:5")["operations"][0]
        self.assertEqual([p["after"] for p in op["routes"][0]["probes"]], ["below_min", "unknown"])

    def test_case_insensitive_identity_unknown_when_only_one_key(self):
        a, b = dict(snapshot([]), pubkey="02aA"), dict(snapshot([]), pubkey="02AA")
        self.assertEqual(self.report(a, b, 0)["identity"], "matching_pubkeys")
        self.assertEqual(self.report(a, snapshot([]), 0)["identity"], "unverified")
        self.assertEqual(self.run_files(a, dict(b, pubkey="02bb")).returncode, 2)

    def test_order_extras_and_null_publication(self):
        old = snapshot([row(), row(2, 10, "x-custom", "usd")])
        new = snapshot([dict(old["nuts"]["4"]["methods"][1], options={"irrelevant": 2}), row()])
        new["nuts"]["42"] = {"foo": 42}
        new["time"] = 123
        self.assertFalse(self.report(old, new, 0)["changed"])

    def test_invalid_input_is_an_error_not_a_change(self):
        cases = ['{"nuts":{"4":{},"4":{}}}', "{", "[]", '{"time":NaN}', {"detail": "not found"},
                 {"nuts": []}, {"nuts": {"4": {"methods": None}}},
                 snapshot([row(6, 5)]), snapshot([row(False, 5)]), snapshot([row(1, -1)]),
                 snapshot([row(2.3, 5)]), snapshot([row(), row()]), snapshot([row()], disabled=None)]
        for case in cases:
            with self.subTest(case=case):
                p = self.run_files(case, {}, "--format", "json")
                self.assertEqual(p.returncode, 2)
                self.assertEqual(p.stdout, "")
                self.assertTrue(p.stderr)

    def test_routes_per_method_unit_and_operation(self):
        common = row()
        op = self.report(snapshot([common]), snapshot([row(unit="msat")]), 1)["operations"][0]
        self.assertEqual([(r["unit"],r["after"]["listing"]) for r in op["routes"]],
                         [("msat","advertised"),("sat","not_advertised")])

    def test_generated_samples_demonstrate_both_edges(self):
        op = self.report(snapshot([row(1, 100)]), snapshot([row(3, 80)]), 1)["operations"][0]
        samples = op["routes"][0]["probes"]
        self.assertEqual([(p["amount"],p["after"]) for p in samples], [(1,"below_min"),(81,"above_max")])

    def test_invalid_probe(self):
        for probe in ("sat:2", "bolt11:sat:-1", "bolt11:sat:1.4"):
            self.assertEqual(self.run_files({}, {}, "--probe", probe).returncode, 2)

    def test_zero_is_a_witness_when_only_zero_changes(self):
        op = self.report(snapshot([row(0, 5)]), snapshot([row(1, 5)]), 1)["operations"][0]
        self.assertEqual(op["routes"][0]["probes"], [
            {"amount": 0, "before": "within_limits", "after": "below_min", "source": "boundary"}
        ])


class PolicyTests(unittest.TestCase):
    def test_status_precedence_and_inclusive_bounds(self):
        route = {"listing": "advertised", "min_amount": 0, "max_amount": 3}
        self.assertEqual([amount_status(False, route, n) for n in (0, 3, 4)],
                         ["within_limits", "within_limits", "above_max"])
        self.assertEqual(amount_status(None, route, 2), "unknown")
        self.assertEqual(amount_status(None, route, 4), "above_max")
        self.assertEqual(amount_status(True, route, 4), "disabled")
        self.assertEqual(amount_status(True, {"listing":"not_advertised"}, 4), "not_advertised")
        self.assertEqual(amount_status(True, {"listing":"unknown"}, 4), "disabled")

    def test_missing_flags_and_unknown_operation(self):
        self.assertIsNone(read_operation({"4": {"methods": []}}, "4").disabled)
        self.assertIsNone(read_operation({}, "5").methods)


if __name__ == "__main__":
    unittest.main()
