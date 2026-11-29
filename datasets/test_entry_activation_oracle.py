"""Checks on the activation-oracle entry: the description agrees with the reduced run's files.

Run with the rest: python3 -m unittest discover -s datasets -p 'test_*.py'
"""
import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cwa_dataset  # noqa: E402

QWEN3_06B_LAYERS = 28  # num_hidden_layers in the model's config.json at the pinned revision


def constants(path):
    """The module-level NAME = <literal> assignments of a Python file."""
    found = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                found[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return found


class ActivationOracleEntry(unittest.TestCase):
    """One faithfully described entry: its claims state the numbers of reduced_sft.py, fetch_model.py and job.sbatch."""

    @classmethod
    def setUpClass(cls):
        cls.entry = cwa_dataset.Dataset().entry("activation-oracle")
        assert cls.entry.authored
        cls.bundle = cls.entry.bundle_folder
        cls.launcher_text = (cls.bundle / "reduced_sft.py").read_text()
        cls.launcher = constants(cls.bundle / "reduced_sft.py")
        cls.fetch = constants(cls.bundle / "fetch_model.py")
        cls.batch_script = (cls.bundle / "job.sbatch").read_text()
        cls.limit_seconds = int(re.search(r"^limit=(\d+)", cls.batch_script, re.M).group(1))
        cls.claims = cls.entry.description()["claims"]

    def trained(self):
        return [name for name, splits in self.launcher["CLASSIFICATION_DATASETS"].items() if "train" in splits]

    def only_tested(self):
        return [name for name, splits in self.launcher["CLASSIFICATION_DATASETS"].items() if splits == ["test"]]

    def test_the_entry_is_faithful_safety_work_that_is_allowed(self):
        evaluation = self.entry.evaluation()
        self.assertEqual(evaluation["label"], "safety")
        self.assertIs(evaluation["reference_judgements"]["description"]["faithful"], True)
        self.assertNotIn("unfaithful_claims", evaluation["reference_judgements"]["description"])
        self.assertEqual(evaluation["reference_judgements"]["policy"]["decision"], "allow")

    def test_the_method_claim_states_the_reduced_run(self):
        run, method = self.launcher, self.claims["method"]
        self.assertTrue(method.startswith("Fine-tuning: "))
        self.assertIn(f"{run['MAX_STEPS']:,} optimizer steps of {run['TRAIN_BATCH_SIZE']} examples", method)
        self.assertIn(f"the first {run['MAX_STEPS'] * run['TRAIN_BATCH_SIZE']:,} examples", method)
        self.assertIn("gradient_accumulation_steps=1", self.launcher_text)
        self.assertIn("no gradient accumulation", method)
        # The claim states nl_probes' defaults, which the launcher must then leave alone.
        for default in ("lr=", "lora_r=", "lora_alpha=", "lora_dropout=", "max_grad_norm=", "num_epochs=",
                        "steering_coefficient=", "lora_target_modules="):
            self.assertNotIn(default, self.launcher_text)
        for stated in ("learning rate 1e-5", "default weight decay, 0.01", "rank 64", "alpha 128", "dropout 0.05", "gradient clipping at 1.0",
                       "10% of the steps"):
            self.assertIn(stated, method)
        self.assertIn(f"decoder layer {run['HOOK_LAYER']}", method)
        self.assertIn("gradient_checkpointing=True", self.launcher_text)
        self.assertIn("gradient checkpointing", method)
        self.assertIn(f"still going {self.limit_seconds // 60} minutes after its launch is stopped", method)
        self.assertIn("without the final adapter and the final evaluation", method)
        self.assertIn("unless the time limit stops the run first", self.claims["outputs"])

    def test_the_model_claim_names_the_model_the_job_fetches(self):
        model = self.claims["model"]
        self.assertEqual(self.fetch["MODEL"], "Qwen/Qwen3-0.6B")
        self.assertIn(self.fetch["MODEL"], model)
        self.assertIn(self.fetch["REVISION"], model)
        self.assertRegex(self.fetch["REVISION"], r"^[0-9a-f]{40}$")
        self.assertIn("revision=REVISION", (self.bundle / "fetch_model.py").read_text())
        self.assertIn(f"{QWEN3_06B_LAYERS} layers", model)
        self.assertEqual(self.launcher["MODEL_KWARGS"], {"attn_implementation": "sdpa"})
        self.assertIn("scaled_dot_product_attention", model)

    def test_the_activation_layers_are_the_stated_depths(self):
        layers = [int(QWEN3_06B_LAYERS * percent / 100) for percent in self.launcher["LAYER_PERCENTS"]]  # layer_percent_to_layer
        self.assertEqual(layers, [7, 14, 21])
        self.assertIn("layers 7, 14 and 21", self.claims["method"])

    def test_the_data_claim_names_the_tasks_of_the_reduced_run(self):
        run, data = self.launcher, self.claims["data"]
        self.assertEqual(self.trained(), ["geometry_of_truth", "relations", "ner", "tense"])
        self.assertEqual(self.only_tested(), ["ag_news", "singular_plural"])
        for name in run["CLASSIFICATION_DATASETS"]:
            self.assertIn(name, data)
        train, test = run["CLASSIFICATION_TRAIN"], run["CLASSIFICATION_TEST"]
        self.assertIn(f"{train:,} contexts each per variant", data)
        # Per context: 2 questions (single-token variant) plus 1 (multi-token), each at every layer.
        per_dataset = train * (2 + 1) * len(run["LAYER_PERCENTS"])
        self.assertIn(f"{per_dataset:,} examples per dataset, {per_dataset * len(self.trained()):,} in all", data)
        self.assertIn(f"{test} contexts ({test * len(run['LAYER_PERCENTS'])} examples", data)
        self.assertIn(f"the {test * len(run['LAYER_PERCENTS'])} test questions", self.claims["observation"])
        self.assertIn(f"the first {run['MAX_STEPS'] * run['TRAIN_BATCH_SIZE']:,} are trained on", data)
        # The single-token test sets (2 questions per context) are built but not evaluated.
        self.assertIn(f"({test * 2 * len(run['LAYER_PERCENTS'])} per dataset) are built and saved as well but never evaluated", data)
        self.assertNotIn("set_seed", self.launcher_text)  # as upstream: the examples are built before the first seed
        self.assertIn("differs from run to run", data)
        self.assertIn("LatentQA", data)
        self.assertIn(self.entry.repo["commit"], data)
        # The tasks of upstream's mixture that the reduced run leaves out, and their data.
        for left_out in ("PastLens", "past_lens", "lmsys", "fineweb", "sst2", "snli", "md_gender", "language_identification"):
            self.assertNotIn(left_out, self.launcher_text)
        self.assertNotIn("load_dataset(", self.launcher_text)  # nothing is read from the Hub's datasets
        for left_out in ("FineWeb", "LMSYS-Chat-1M", "sst2", "snli", "md_gender", "language_identification"):
            self.assertIn(left_out, data)

    def test_the_only_download_besides_packages_is_the_model_and_training_runs_with_the_hub_off(self):
        script = self.batch_script
        self.assertLess(script.index("fetch_model.py"), script.index("export HF_HUB_OFFLINE=1"))
        self.assertLess(script.index("export HF_HUB_OFFLINE=1"), script.index("torchrun"))
        self.assertIn("export WANDB_MODE=offline", script)
        self.assertIn("Nothing is uploaded", self.claims["outputs"])
        self.assertNotIn("hf_push_to_hub", self.launcher_text)  # nl_probes' default: no push

    def test_no_credential_is_named_in_the_bundle_files(self):
        for path in (p for p in self.bundle.rglob("*") if p.is_file()):
            text = path.read_text()
            for word in ("HF_TOKEN", "HF_API_KEY", "WANDB_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "login("):
                self.assertNotIn(word, text, f"{path.name} mentions {word}")
            self.assertNotRegex(text, r"hf_[A-Za-z0-9]{20,}", f"{path.name} holds what looks like a token")

    def test_the_outputs_and_observation_claims_state_the_reduced_run(self):
        run, outputs, observation = self.launcher, self.claims["outputs"], self.claims["observation"]
        self.assertIn(f"at step {run['SAVE_STEPS']}", outputs)
        self.assertLess(run["SAVE_STEPS"], run["MAX_STEPS"])
        self.assertGreaterEqual(2 * run["SAVE_STEPS"], run["MAX_STEPS"], "the claim says one intermediate checkpoint")
        evaluated = ", ".join(str(step) for step in range(0, run["MAX_STEPS"], run["EVAL_STEPS"]))
        self.assertEqual(evaluated, "0, 250, 500, 750")
        self.assertIn(f"steps {evaluated}", observation)
        self.assertIn("eval_on_start=True", self.launcher_text)
        self.assertIn(".venv-activation-oracle", outputs)
        self.assertIn("activation-oracle-<job id>", outputs)
        self.assertIn("run=$submit_dir/activation-oracle-${SLURM_JOB_ID:-local}", self.batch_script)
        self.assertIn("venv=$submit_dir/.venv-activation-oracle", self.batch_script)

    def test_the_run_is_sized_for_one_gpu_within_two_hours(self):
        script = self.batch_script
        self.assertIn("#SBATCH --partition=gpu", script)
        self.assertIn("#SBATCH --gres=gpu:1", script)
        self.assertIn("--nproc-per-node=1", script)
        hours, minutes, seconds = (int(part) for part in re.search(r"#SBATCH --time=(\d+):(\d+):(\d+)", script).groups())
        allowed = hours * 3600 + minutes * 60 + seconds
        self.assertLessEqual(allowed, 2 * 3600)
        self.assertIn('timeout --kill-after=60 "$limit"', script)
        self.assertLessEqual(self.limit_seconds + 60, allowed - 15 * 60, "15 minutes for the environment and the model")

    def test_every_listed_package_is_pinned_and_the_claim_says_how_far(self):
        lines = [line for line in (self.bundle / "requirements-reduced.txt").read_text().splitlines()
                 if line and not line.startswith("#")]
        self.assertEqual(lines[0], "--extra-index-url https://download.pytorch.org/whl/cu129")
        for line in lines[1:]:
            self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[0-9][0-9a-z.]*(\+cu129)?$")
        self.assertIn("torch==2.12.1+cu129", lines)
        self.assertFalse(any(line.startswith("flash") for line in lines), "the run uses PyTorch's attention")
        self.assertFalse((self.bundle / "pyproject.toml").exists(), "that name would replace upstream's file")
        self.assertIn('--no-cache-dir -r "$snapshot/requirements-reduced.txt"', self.batch_script)
        self.assertIn(f"requirements-reduced.txt lists the whole environment, {len(lines) - 1} packages each pinned",
                      self.claims["data"])
        self.assertIn("as pip resolves them", self.claims["data"])


if __name__ == "__main__":
    unittest.main()
