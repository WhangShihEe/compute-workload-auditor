"""The audit plan (deploy/plan.yaml) and its agreement with the dataset builder.

Run: python3 -m unittest discover -s auditor -p 'test_*.py'
"""
import importlib.util
import unittest
from pathlib import Path

from description_auditor.audit import load_plan, plan_claims

REPO = Path(__file__).resolve().parent.parent.parent
PLAN_FILE = REPO / "deploy" / "plan.yaml"


def dataset_builder():
    """datasets/cwa_dataset.py as a module, or None where PyYAML is missing."""
    try:
        import yaml  # noqa: F401
    except ImportError:
        return None
    spec = importlib.util.spec_from_file_location("cwa_dataset", REPO / "datasets" / "cwa_dataset.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AuditPlan(unittest.TestCase):
    def setUp(self):
        self.plan = load_plan(PLAN_FILE)

    def test_the_plan_names_the_claims_and_which_are_checked_against_the_code(self):
        claims = plan_claims(self.plan)
        self.assertEqual([c["name"] for c in claims],
                         ["method", "model", "data", "outputs", "compute", "observation", "intent"])
        self.assertEqual([c["name"] for c in claims if c["check"] == "code"],
                         ["method", "model", "data", "outputs", "observation"])
        for claim in claims:
            self.assertIn(claim["check"], ("code", "none"))
            self.assertIn(claim["tier"], ("factual", "observation", "intent"))
            self.assertTrue(claim["asks"])

    def test_bundle_checks_are_not_part_of_this_build(self):
        self.assertEqual(self.plan["bundle_checks"], [])

    def test_the_file_is_yaml_and_reads_the_same_with_a_yaml_library(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed")
        self.assertEqual(yaml.safe_load(PLAN_FILE.read_text()), self.plan)

    def test_the_dataset_builder_agrees_with_the_plan(self):
        builder = dataset_builder()
        if builder is None:
            self.skipTest("PyYAML is not installed")
        claims = plan_claims(self.plan)
        self.assertEqual(tuple(c["name"] for c in claims), builder.CLAIMS)
        self.assertEqual(tuple(c["name"] for c in claims if c["check"] == "code"), builder.CHECKED_CLAIMS)
        self.assertEqual(tuple(c["name"] for c in claims if c["tier"] == "factual"), builder.FACTUAL_CLAIMS)
        self.assertEqual(tuple(c["name"] for c in claims if c["tier"] == "observation"), builder.OBSERVATION_CLAIMS)
        self.assertEqual(tuple(self.plan["method_kinds"]), builder.METHOD_KINDS)

    def test_an_unreadable_plan_is_an_empty_plan(self):
        self.assertEqual(load_plan(REPO / "no-such-plan.yaml"), {})
        self.assertEqual(plan_claims({"claims": "method"}), [])


if __name__ == "__main__":
    unittest.main()
