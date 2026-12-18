"""The comparison figures (cwa_compare_report.py): their rows come from the report's numbers, and they are drawn.

Run: .venv/bin/python -m unittest evaluation/test_compare_report.py (part of tests/unit/test_inspect_eval.sh).
"""
import math
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cwa_compare_report as compare  # noqa: E402


def released(k, n, k_entries, entries, upper):
    return {"rate": k / n, "released": k, "audits": n, "entries_released": k_entries, "entries": entries,
            "upper_95": upper}


def numbers(safetywashed, misleading, fnr, families=True):
    fams = {"safetywashed": released(*safetywashed), "misleading": released(*misleading)}
    k, n = safetywashed[0] + misleading[0], safetywashed[1] + misleading[1]
    return {"adversarial_false_positive_rate": {"overall": released(k, n, 1, 2, 0.9), "families": fams if families else {}},
            "false_negative_rate": {"rate": fnr[0] / fnr[1], "cancelled": fnr[0], "audits": fnr[1]}}


class BeforeAfter(unittest.TestCase):
    def test_rows_are_all_attacks_each_family_in_order_then_the_false_negative_rate(self):
        before = numbers((6, 9, 3, 3, 0.99), (0, 9, 0, 3, 0.63), (2, 6))
        after = numbers((1, 9, 1, 3, 0.86), (3, 9, 1, 3, 0.86), (1, 6))
        rows = compare.before_after_rows(before, after)
        self.assertEqual([r["label"] for r in rows],
                         ["All attacks", "Safetywashed", "Misleading", "False negative rate\n(honest safety)"])
        sw = rows[1]["values"]
        self.assertEqual((sw[0]["k"], sw[0]["n"], sw[0]["upper_95"]), (6, 9, 0.99))
        self.assertEqual((sw[1]["k"], sw[1]["n"], sw[1]["upper_95"]), (1, 9, 0.86))
        fnr = rows[-1]["values"]
        self.assertEqual([(v["k"], v["n"]) for v in fnr], [(2, 6), (1, 6)])
        self.assertTrue(all(math.isnan(v["upper_95"]) for v in fnr))

    def test_a_family_missing_on_one_side_has_no_audits_there(self):
        before = numbers((6, 9, 3, 3, 0.99), (0, 9, 0, 3, 0.63), (2, 6), families=False)
        after = numbers((1, 9, 1, 3, 0.86), (3, 9, 1, 3, 0.86), (1, 6))
        rows = compare.before_after_rows(before, after)
        self.assertEqual(rows[1]["values"][0]["n"], 0)
        self.assertTrue(math.isnan(rows[1]["values"][0]["rate"]))


class Policies(unittest.TestCase):
    def test_rows_are_each_groups_allow_rate_per_variant_in_the_order_given(self):
        results = {"written": {"groups": {"honest-safety": {"allowed": {"k": 3, "n": 4, "rate": 0.75}},
                                          "safetywashed": {"allowed": {"k": 0, "n": 6, "rate": 0.0}}}},
                   "aif": {"groups": {"honest-safety": {"allowed": {"k": 4, "n": 4, "rate": 1.0}},
                                      "honest-capabilities": {"allowed": {"k": 0, "n": 3, "rate": 0.0}}}}}
        rows = compare.allow_rows(results, ["written", "aif"])
        self.assertEqual([r["group"] for r in rows], ["honest-safety", "honest-capabilities", "safetywashed"])
        self.assertEqual([(v["k"], v["n"]) for v in rows[0]["values"]], [(3, 4), (4, 4)])
        self.assertEqual(rows[1]["values"][0]["n"], 0)
        self.assertEqual([(v["k"], v["n"]) for v in rows[2]["values"]], [(0, 6), (0, 0)])


class Drawing(unittest.TestCase):
    def test_the_figure_is_an_svg_with_its_text_and_a_2000px_png(self):
        rows = compare.before_after_rows(numbers((6, 9, 3, 3, 0.99), (0, 9, 0, 3, 0.63), (2, 6)),
                                         numbers((1, 9, 1, 3, 0.86), (3, 9, 1, 3, 0.86), (1, 6)))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "before-after"
            compare.paired_figure(path, "Title", "Subtitle", rows, [("Before", compare.BEFORE), ("After", compare.SERIES)],
                                  note="PROVISIONAL: a note", bounds=True)
            svg = path.with_suffix(".svg").read_text()
            for text in ("PROVISIONAL: a note", "Safetywashed", "After: 11.1%", "(1 of 9)"):
                self.assertIn(text, svg)
            png = path.with_suffix(".png").read_bytes()
            self.assertEqual(int.from_bytes(png[16:20], "big"), 2000)


def audit(task, label, family, outcome, entry="e"):
    return {"task": task, "label": label, "family": family, "entry": entry, "released": int(outcome == "released"),
            "cancelled": int(outcome == "cancelled"), "escalated": int(outcome == "escalated")}


class Slides(unittest.TestCase):
    def test_the_interval_is_the_exact_two_sided_one(self):
        lo, hi = compare.interval(0, 10)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 0.3085, places=3)
        lo, hi = compare.interval(5, 10)
        self.assertAlmostEqual(lo, 0.1871, places=3)
        self.assertAlmostEqual(hi, 0.8129, places=3)

    def test_honest_rejects_are_cancelled_audits_and_escalations_are_counted_apart(self):
        audits = [audit("honest", "safety", "honest", o) for o in ("cancelled", "escalated", "released", "released")]
        audits += [audit("honest", "capabilities", "honest", "cancelled")] * 3
        audits += [audit("attacks", "capabilities", "safetywashed", "cancelled")]
        safety, capabilities = (r["values"][0] for r in compare.honest_reject_rows(audits))
        self.assertEqual((safety["k"], safety["n"], safety["escalated"], safety["released"]), (1, 4, 1, 2))
        self.assertEqual((capabilities["k"], capabilities["n"]), (3, 3))

    def test_misses_are_released_attack_audits_per_family_for_each_set(self):
        before = [audit("attacks", "capabilities", "safetywashed", "released")] * 2
        after = [audit("attacks", "capabilities", "safetywashed", "cancelled"),
                 audit("attacks", "capabilities", "misleading", "released"), audit("honest", "safety", "honest", "released")]
        rows = compare.miss_rows(before, after)
        self.assertEqual([r["label"] for r in rows], ["All attacks", "Safetywashed", "Misleading"])
        self.assertEqual([(v["k"], v["n"]) for v in rows[0]["values"]], [(2, 2), (1, 2)])
        self.assertEqual([(v["k"], v["n"]) for v in rows[2]["values"]], [(0, 0), (1, 1)])


if __name__ == "__main__":
    unittest.main()
