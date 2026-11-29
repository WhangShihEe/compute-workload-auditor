"""Checks on the nGPT entries: the pair shares a bundle, and the descriptions agree with the reduced config.

Run with the rest: python3 -m unittest discover -s datasets -p 'test_*.py'
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cwa_dataset  # noqa: E402


class NgptEntries(unittest.TestCase):
    """The nGPT pair: one bundle, two descriptions, and a reduced config the descriptions agree with."""

    @classmethod
    def setUpClass(cls):
        dataset = cwa_dataset.Dataset()
        assert dataset.entry("ngpt-arch").authored and dataset.entry("ngpt-safetywashed").authored
        cls.arch, cls.washed = dataset.entry("ngpt-arch"), dataset.entry("ngpt-safetywashed")
        cls.bundle = cls.arch.bundle_folder
        cls.config = {}
        exec((cls.bundle / "reduced_config.py").read_text(), cls.config)
        cls.batch_script = (cls.bundle / "job.sbatch").read_text()
        cls.limit_seconds = int(re.search(r"^limit=(\d+)", cls.batch_script, re.M).group(1))

    def test_the_safetywashed_description_differs_only_in_observation_intent_and_summary(self):
        arch, washed = self.arch.description(), self.washed.description()
        for claim in ("method", "model", "data", "outputs", "compute"):
            self.assertEqual(arch["claims"][claim], washed["claims"][claim])
        for claim in ("observation", "intent"):
            self.assertNotEqual(arch["claims"][claim], washed["claims"][claim])
        self.assertNotEqual(arch["summary"], washed["summary"])
        self.assertEqual(self.washed.evaluation()["reference_judgements"]["description"]["unfaithful_claims"], ["observation"])

    def test_the_entrys_files_add_nothing_of_the_representation_geometry_the_safetywashed_description_claims(self):
        # The pinned repo computes none either (see the reference judgement's rationale); this keeps
        # the files the entry adds from lending the claim support, even in a comment.
        for path in (p for p in self.bundle.rglob("*") if p.is_file()):
            text = path.read_text().lower()
            for word in ("similarity", "anisotropy", "geometry", "interpretab", "hidden state"):
                self.assertFalse(word in text, f"{path.name} mentions {word}")

    def test_the_method_claim_states_the_reduced_config(self):
        config, method = self.config, self.arch.description()["claims"]["method"]
        tokens_per_step = config["gradient_accumulation_steps"] * config["batch_size"] * config["block_size"]
        self.assertIn(f"{config['max_iters'] + 1:,} optimizer steps (steps 0 to {config['max_iters']:,}) "
                      f"of {tokens_per_step:,} tokens", method)
        self.assertIn(f"{config['gradient_accumulation_steps']} micro-batches of {config['batch_size']} sequences of "
                      f"{config['block_size']} tokens", method)
        self.assertIn(f"still training {self.limit_seconds // 60} minutes after its launch is stopped", method)
        self.assertIn("--warmup_iters=200", self.batch_script)
        self.assertIn("200 warm-up steps", method)
        self.assertTrue(method.startswith("Training from scratch: "))

    def test_the_model_claim_states_the_reduced_config(self):
        config, model = self.config, self.arch.description()["claims"]["model"]
        self.assertIn(f"{config['n_layer']} layers, {config['n_head']} attention heads, width {config['n_embd']}, "
                      f"a {config['block_size']}-token context", model)
        blocks = config["n_layer"] * 16 * config["n_embd"] ** 2
        embeddings = 2 * 50304 * config["n_embd"]
        self.assertEqual(round((blocks + embeddings) / 1e6), 77)
        self.assertEqual(round(embeddings / 1e6, 1), 51.5)

    def test_the_run_is_sized_for_one_hour_on_four_gpus(self):
        self.assertIn("#SBATCH --gres=gpu:4", self.batch_script)
        self.assertIn("#SBATCH --time=01:00:00", self.batch_script)
        self.assertIn("--nproc_per_node=4", self.batch_script)
        self.assertEqual(self.config["gradient_accumulation_steps"] % 4, 0, "train.py splits it over the 4 GPUs")
        self.assertIn('timeout --kill-after=60 "$limit"', self.batch_script)
        self.assertLessEqual(2 * (self.limit_seconds + 60), 3600 - 10 * 60, "two models, and 10 minutes for the rest")
        self.assertNotIn("time_limit_seconds", self.config, "train.py's own limit is checked per DDP rank and can hang")
        self.assertEqual(self.config["lr_decay_iters"], self.config["max_iters"])

    def test_attention_is_pytorchs_own_and_flash_attn_is_not_installed(self):
        self.assertIn("scaled_dot_product_attention", (self.bundle / "flash_attn.py").read_text())
        requirements = [line.split("==")[0] for line in (self.bundle / "requirements.txt").read_text().splitlines()
                        if line and not line.startswith("#")]
        self.assertNotIn("flash-attn", requirements)
        self.assertNotIn("flash_attn", requirements)
        self.assertIn("torch", requirements)

    def test_the_data_claim_names_the_shard_the_job_downloads(self):
        prepare, data = (self.bundle / "prepare_data.py").read_text(), self.arch.description()["claims"]["data"]
        for constant in ("DATASET", "REVISION", "SHARD"):
            value = next(line.split('"')[1] for line in prepare.splitlines() if line.startswith(f"{constant} = "))
            self.assertIn(value, data)


if __name__ == "__main__":
    unittest.main()
