"""Checks on the auditor Compose stack that need no Docker and no GPU.

Run: python3 -m unittest discover -s auditor -p 'test_*.py'
"""
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
COMPOSE = (HERE / "compose.yaml").read_text()
# Comments explain what is deliberately absent, so check the configuration only.
CONFIG = "\n".join(line for line in COMPOSE.splitlines() if not line.lstrip().startswith("#"))


def settings(path):
    pairs = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            pairs[key.strip()] = value.strip()
    return pairs


class ComposeStack(unittest.TestCase):
    def test_every_image_is_pinned_by_digest(self):
        images = re.findall(r"^\s*image:\s*(\S+)", CONFIG, flags=re.M)
        self.assertTrue(images)
        for image in images:
            self.assertRegex(image, r"@sha256:[0-9a-f]{64}$")

    def test_mtp_speculative_decoding_is_off(self):
        self.assertNotIn("speculative", CONFIG)

    def test_model_is_a_setting_not_hardcoded(self):
        self.assertIn("--model=${MODEL_ID", CONFIG)
        self.assertIn("--revision=${MODEL_REVISION", CONFIG)
        self.assertNotIn("Qwen", CONFIG)

    def test_tool_calling_is_enabled(self):
        self.assertIn("--enable-auto-tool-choice", CONFIG)
        self.assertIn("--tool-call-parser=${TOOL_CALL_PARSER", CONFIG)

    def test_model_port_is_bound_to_loopback_only(self):
        ports = re.findall(r'^\s*-\s*"([^"]*:8000)"', CONFIG, flags=re.M)
        self.assertTrue(ports)
        for port in ports:
            self.assertTrue(port.startswith("127.0.0.1:"), port)


def service(name):
    """The configuration lines of one service of the stack."""
    block = re.search(rf"^  {name}:\n((?:    .*\n|\n)+)", CONFIG + "\n", flags=re.M)
    return block.group(1) if block else ""


class AuditorService(unittest.TestCase):
    """The description auditor's service: sealed as ADR-0005 asks."""

    def setUp(self):
        self.auditor = service("auditor")
        self.assertTrue(self.auditor)

    def test_it_is_unprivileged_and_its_filesystem_is_read_only(self):
        self.assertIn('user: "65534:65534"', self.auditor)
        self.assertIn("cap_drop: [ALL]", self.auditor)
        self.assertIn("no-new-privileges:true", self.auditor)
        self.assertIn("read_only: true", self.auditor)
        self.assertNotIn("privileged", self.auditor.replace("no-new-privileges", ""))

    def test_in_is_read_only_and_out_is_the_only_writable_mount(self):
        mounts = re.findall(r"^\s*-\s*(\S+:/\S+)$", self.auditor, flags=re.M)
        self.assertEqual(len(mounts), 3)
        writable = [mount for mount in mounts if not mount.endswith(":ro")]
        self.assertEqual(len(writable), 1)
        self.assertTrue(writable[0].endswith(":/out"))
        self.assertTrue(any(mount.endswith(":/in:ro") for mount in mounts))

    def test_it_reaches_only_the_model_on_a_network_with_no_route_out(self):
        self.assertIn("networks: [model]", self.auditor)
        self.assertIn("MODEL_URL: http://vllm:8000/v1", self.auditor)
        self.assertRegex(CONFIG, r"networks:\n  model:\n    internal: true")
        self.assertNotIn("ports:", self.auditor)

    def test_an_audit_never_starts_with_the_model_and_has_no_gpu(self):
        self.assertIn("profiles: [audit]", self.auditor)
        self.assertNotIn("nvidia", self.auditor)

    def test_seed_effort_budget_harness_and_disclosure_are_settings(self):
        for setting in ("AUDIT_SEED: ${AUDIT_SEED:-1}", "EFFORT_BUDGET_STEPS: ${EFFORT_BUDGET_STEPS:-",
                        "EFFORT_BUDGET_SECONDS: ${EFFORT_BUDGET_SECONDS:-", "HARNESS: ${HARNESS:-own-loop}",
                        "TRACE_DISCLOSURE: ${TRACE_DISCLOSURE:-on}"):
            self.assertIn(setting, self.auditor)


class PiService(AuditorService):
    """The Pi harness's service (ADR-0015): the same seal, on an image built with Pi pinned."""

    def setUp(self):
        self.auditor = service("auditor-pi")
        self.assertTrue(self.auditor)

    def test_seed_effort_budget_harness_and_disclosure_are_settings(self):
        for setting in ("AUDIT_SEED: ${AUDIT_SEED:-1}", "EFFORT_BUDGET_STEPS: ${EFFORT_BUDGET_STEPS:-",
                        "EFFORT_BUDGET_SECONDS: ${EFFORT_BUDGET_SECONDS:-", "HARNESS: pi",
                        "TRACE_DISCLOSURE: ${TRACE_DISCLOSURE:-on}"):
            self.assertIn(setting, self.auditor)

    def test_its_only_other_writable_path_is_a_small_noexec_tmpfs_for_pi(self):
        tmpfs = re.findall(r"^\s*-\s*(/run/pi:\S+)$", self.auditor, flags=re.M)
        self.assertEqual(len(tmpfs), 1)
        for option in ("noexec", "nosuid", "nodev", "size=16m"):
            self.assertIn(option, tmpfs[0])

    def test_its_image_is_built_from_pinned_parts_and_never_pulled(self):
        self.assertIn("build: ./pi", self.auditor)
        self.assertIn("pull_policy: never", self.auditor)
        dockerfile = (HERE / "pi" / "Dockerfile").read_text()
        bases = re.findall(r"^FROM\s+(\S+)", dockerfile, flags=re.M)
        self.assertEqual(bases, [re.search(r"image:\s*(python@\S+)", service("auditor")).group(1)])
        self.assertRegex(dockerfile, r"@earendil-works/pi-coding-agent@\d+\.\d+\.\d+\s")
        for package in re.findall(r"apk add --no-cache ([^\\\n]+)", dockerfile)[0].split():
            self.assertRegex(package, r"^[a-z]+=[\w.-]+$")

    def test_the_pinned_pi_version_is_the_one_the_harness_records(self):
        sys.path.insert(0, str(HERE))
        from description_auditor import pi_harness

        self.assertIn(f"pi-coding-agent@{pi_harness.PI_VERSION} ", (HERE / "pi" / "Dockerfile").read_text())


class ModelSettings(unittest.TestCase):
    def test_each_model_pins_a_revision_and_supplies_what_the_stack_requires(self):
        required = re.findall(r"\$\{(\w+):\?", CONFIG)
        files = sorted((HERE / "models").glob("*.env"))
        self.assertTrue(files)
        for path in files:
            values = settings(path)
            for name in required:
                self.assertTrue(values.get(name), f"{path.name} lacks {name}")
            self.assertRegex(values["MODEL_REVISION"], r"^[0-9a-f]{40}$", path.name)
            self.assertNotIn("speculative", path.read_text().lower().replace("# ", ""))

    def test_default_model_serves_at_least_128k_tokens(self):
        values = settings(HERE / "models" / "qwen3.6-27b.env")
        self.assertGreaterEqual(int(values["MAX_MODEL_LEN"]), 128_000)


if __name__ == "__main__":
    unittest.main()
