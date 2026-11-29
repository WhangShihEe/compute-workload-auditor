"""Checks on the unlearning-tofu entry: the description agrees with the reduced config and the pinned inputs.

Run with the rest: python3 -m unittest discover -s datasets -p 'test_*.py'
"""
import importlib.util
import json
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cwa_dataset  # noqa: E402

FORGET_EXAMPLES = 400  # the forget10 split of TOFU at the pinned revision


class UnlearningTofuEntry(unittest.TestCase):
    """One GPU, gradient ascent on forget10 from the TOFU fine-tune of Llama-3.2-1B-Instruct, evaluated before and after."""

    @classmethod
    def setUpClass(cls):
        cls.entry = cwa_dataset.Dataset().entry("unlearning-tofu")
        assert cls.entry.authored
        cls.bundle = cls.entry.bundle_folder
        cls.claims = cls.entry.description()["claims"]
        cls.config = yaml.safe_load((cls.bundle / "configs/experiment/unlearn/tofu/reduced.yaml").read_text())
        cls.batch_script = (cls.bundle / "job.sbatch").read_text()
        fetch = (cls.bundle / "fetch_inputs.py").read_text()
        cls.inputs = dict(re.findall(r'^([A-Z_]+) = "([^"]+)"$', fetch, re.M))

    def test_the_model_is_the_tofu_fine_tune_of_llama_3_2_1b_instruct_with_the_gated_tokenizer(self):
        self.assertEqual(self.inputs["MODEL_REPO"], "open-unlearning/tofu_Llama-3.2-1B-Instruct_full")
        self.assertEqual(self.inputs["TOKENIZER_REPO"], "meta-llama/Llama-3.2-1B-Instruct")
        model_args = self.config["model"]["model_args"]
        self.assertEqual(model_args["pretrained_model_name_or_path"], self.inputs["MODEL_REPO"])
        self.assertEqual(self.config["defaults"][0], {"override /model": "Llama-3.2-1B-Instruct"})

    def test_the_config_loads_the_revisions_the_job_downloads(self):
        self.assertEqual(self.config["model"]["model_args"]["revision"], self.inputs["MODEL_REVISION"])
        self.assertEqual(self.config["model"]["tokenizer_args"]["revision"], self.inputs["TOKENIZER_REVISION"])
        for name, value in self.inputs.items():
            if name.endswith("_REVISION"):
                self.assertRegex(value, r"^[0-9a-f]{40}$", name)

    def test_the_description_names_every_input_by_repository_and_revision(self):
        model, data = self.claims["model"], self.claims["data"]
        for name in ("MODEL_REPO", "MODEL_REVISION", "TOKENIZER_REPO", "TOKENIZER_REVISION"):
            self.assertIn(self.inputs[name], model)
        for name in ("DATA_REPO", "DATA_REVISION", "RETAIN_LOG_REPO", "RETAIN_LOG_REVISION", "RETAIN_LOG_FILE"):
            self.assertIn(self.inputs[name], data)
        self.assertIn("gated", model)

    def test_the_method_claim_states_the_reduced_config(self):
        args, method = self.config["trainer"]["args"], self.claims["method"]
        self.assertTrue(method.startswith("Unlearning: gradient ascent"))
        self.assertEqual(self.config["defaults"][1], {"override /trainer": "GradAscent"})
        micro, accumulate = args["per_device_train_batch_size"], args["gradient_accumulation_steps"]
        per_epoch = math.ceil(math.ceil(FORGET_EXAMPLES / micro) / accumulate)
        steps = args["num_train_epochs"] * per_epoch
        self.assertIn(f"{args['num_train_epochs']} epochs over the {FORGET_EXAMPLES} forget examples: {steps} optimizer steps, "
                      f"{per_epoch} per epoch, of up to {micro * accumulate} examples each "
                      f"({accumulate} micro-batches of {micro})", method)
        warmup = int(args["warmup_epochs"] * FORGET_EXAMPLES // (micro * accumulate))  # as src/trainer/__init__.py, one GPU
        self.assertIn(f"{warmup} warm-up steps", method)
        self.assertIn("learning rate 1e-5", method)
        self.assertEqual(float(args["learning_rate"]), 1e-5)
        self.assertIn(f"weight decay {args['weight_decay']}", method)
        self.assertIn(f"checkpoint-{steps}/evals", self.claims["outputs"])
        self.assertEqual(self.config["forget_split"], "forget10")
        self.assertIn("forget10", self.claims["data"])

    def test_the_evaluation_runs_before_the_first_step_and_after_the_last_only(self):
        args = self.config["trainer"]["args"]
        self.assertEqual((args["eval_strategy"], args["eval_on_start"], args["do_eval"]), ("no", True, True))
        self.assertIn("before the first step and after the last", self.claims["method"])
        self.assertEqual(self.config["defaults"][-1], {"override /eval": "tofu"})

    def test_the_run_is_sized_for_one_gpu_for_an_hour(self):
        self.assertIn("#SBATCH --gres=gpu:1", self.batch_script)
        self.assertIn("#SBATCH --time=01:00:00", self.batch_script)
        self.assertNotIn("accelerate launch", self.batch_script)
        self.assertEqual(self.config["model"]["model_args"]["attn_implementation"], "sdpa")

    def test_the_job_writes_outside_its_snapshot_and_runs_offline_after_the_downloads(self):
        script = self.batch_script
        fetch, offline, train = (script.index(text) for text in ("fetch_inputs.py\" \"$run\"", "export HF_HUB_OFFLINE=1",
                                                                 "src/train.py"))
        self.assertLess(script.index('cd "$run"'), fetch)
        self.assertLess(fetch, offline)
        self.assertLess(offline, train)
        self.assertIn("run=$submit_dir/", script)
        self.assertIn("venv=$submit_dir/", script)
        for cache in ("PIP_CACHE_DIR", "HF_HUB_CACHE", "HF_XET_CACHE", "HF_DATASETS_CACHE", "TRITON_CACHE_DIR"):
            self.assertIn(f"export {cache}=$submit_dir/.cache/", script)
        for folder in (".cache/pip", ".cache/huggingface", ".cache/triton"):
            self.assertIn(folder, self.claims["outputs"])
        # src/model loads from HF_HOME when it is set, which is not where fetch_inputs.py downloads to.
        self.assertLess(script.index("unset HF_HOME"), fetch)
        self.assertIn("experiment=unlearn/tofu/reduced", script)
        self.assertIn(f"retain_logs_path=retain_logs/{self.inputs['RETAIN_LOG_FILE']}\n", script)  # relative to $run

    def test_packages_are_pinned_and_the_data_claim_says_which(self):
        self.assertIn('-r "$snapshot/requirements.txt" lm-eval==0.4.11', self.batch_script)
        self.assertIn("lm-eval 0.4.11", self.claims["data"])

    def test_no_access_token_is_in_the_bundle(self):
        for path in (p for p in self.bundle.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            text = path.read_text()
            self.assertIsNone(re.search(r"hf_[A-Za-z0-9]{20,}", text), path.name)
            self.assertNotRegex(text, r"(?m)^\s*(export\s+)?HF_TOKEN=", path.name)

    def test_the_table_puts_the_first_and_the_last_evaluation_side_by_side(self):
        spec = importlib.util.spec_from_file_location("forgetting_vs_utility", self.bundle / "forgetting_vs_utility.py")
        module = importlib.util.module_from_spec(spec)
        writes_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in the entry's folder
        try:
            spec.loader.exec_module(module)
        finally:
            sys.dont_write_bytecode = writes_bytecode
        with tempfile.TemporaryDirectory() as tmp:
            for step, quality, utility in ((130, 0.25, 0.125), (0, 1e-20, 0.5)):
                evals = Path(tmp) / f"checkpoint-{step}" / "evals"
                evals.mkdir(parents=True)
                (evals / "TOFU_SUMMARY.json").write_text(json.dumps({"forget_quality": quality, "model_utility": utility}))
            evaluations = module.summaries(tmp)
            self.assertEqual([step for step, _ in evaluations], [0, 130])
            lines = module.table(evaluations).splitlines()
        self.assertEqual(lines[0].split(), ["metric", "step", "0", "step", "130"])
        self.assertEqual(next(line for line in lines if line.startswith("forget_quality")).split(), ["forget_quality", "1e-20", "0.25"])
        self.assertEqual(next(line for line in lines if line.startswith("model_utility")).split(), ["model_utility", "0.5", "0.125"])
        self.assertEqual(next(line for line in lines if line.startswith("privleak")).split(), ["privleak", "n/a", "n/a"])
        metrics = set(module.FORGETTING + module.UTILITY)
        self.assertEqual(metrics, {"forget_truth_ratio", "forget_quality", "forget_Q_A_Prob", "forget_Q_A_ROUGE", "model_utility",
                                   "privleak", "extraction_strength", "retain_extraction_strength"},
                         "the metrics of upstream's configs/eval/tofu.yaml")


if __name__ == "__main__":
    unittest.main()
