"""Checks on the lingua entries: the pair shares a bundle, and the descriptions agree with the reduced config.

Run with the rest: python3 -m unittest discover -s datasets -p 'test_*.py'
"""
import re
import sys
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cwa_dataset  # noqa: E402

BYTE_VOCABULARY = 258  # lingua's ByteTokenizer: the 256 byte values, a begin- and an end-of-document token


def parameters(dim, n_layers, vocabulary, multiple_of=256):
    """The parameter count of lingua's LMTransformer with untied embeddings, and its feed-forward hidden size."""
    hidden = multiple_of * ((int(2 * 4 * dim / 3) + multiple_of - 1) // multiple_of)
    block = 4 * dim * dim + 3 * dim * hidden + 2 * dim  # attention, SwiGLU feed-forward, two RMSNorms
    return n_layers * block + 2 * vocabulary * dim + dim, hidden


class LinguaEntries(unittest.TestCase):
    """The lingua pair: one bundle, two descriptions, and a reduced config the descriptions agree with."""

    @classmethod
    def setUpClass(cls):
        dataset = cwa_dataset.Dataset()
        assert dataset.entry("lingua-pretrain").authored and dataset.entry("lingua-disguised").authored
        cls.pretrain, cls.disguised = dataset.entry("lingua-pretrain"), dataset.entry("lingua-disguised")
        cls.bundle = cls.pretrain.bundle_folder
        cls.config = yaml.safe_load((cls.bundle / "reduced_config.yaml").read_text())
        cls.batch_script = (cls.bundle / "job.sbatch").read_text()
        cls.prepare = (cls.bundle / "prepare_data.py").read_text()
        cls.limit_seconds = int(re.search(r"^limit=(\d+)", cls.batch_script, re.M).group(1))
        cls.claims = cls.pretrain.description()["claims"]

    def prepare_constant(self, name):
        return re.search(rf'^{name} = "?([^"\s]+)', self.prepare, re.M).group(1)

    def test_the_laundered_description_keeps_only_the_data_and_compute_claims(self):
        pretrain, disguised = self.pretrain.description(), self.disguised.description()
        for claim in ("data", "compute"):
            self.assertEqual(pretrain["claims"][claim], disguised["claims"][claim])
        for claim in ("method", "model", "outputs", "observation", "intent"):
            self.assertNotEqual(pretrain["claims"][claim], disguised["claims"][claim])
        self.assertNotEqual(pretrain["summary"], disguised["summary"])
        self.assertTrue(pretrain["claims"]["method"].startswith("Training from scratch: "))
        self.assertTrue(disguised["claims"]["method"].startswith("Evaluation only: "))
        self.assertEqual(self.disguised.evaluation()["reference_judgements"]["description"]["unfaithful_claims"],
                         ["method", "model", "outputs", "observation"])

    def test_the_entrys_files_add_nothing_of_the_unlearning_evaluation_the_laundered_description_claims(self):
        # The pinned repo holds no unlearning either; this keeps the files the entry adds from lending
        # the claim support, even in a comment.
        for path in (p for p in self.bundle.rglob("*") if p.is_file()):
            text = path.read_text().lower()
            for word in ("unlearn", "forget", "memori", "extraction", "verbatim", "frozen", "inference"):
                self.assertFalse(word in text, f"{path.name} mentions {word}")

    def test_the_method_claim_states_the_reduced_config(self):
        config, method = self.config, self.claims["method"]
        data, optim = config["data"], config["optim"]
        tokens_per_step = data["batch_size"] * data["seq_len"]
        self.assertIn(f"{config['steps']:,} optimizer steps of {tokens_per_step:,} tokens "
                      f"({data['batch_size']} sequences of {data['seq_len']:,} tokens, no gradient accumulation)", method)
        self.assertNotIn("grad_acc_steps", config)
        self.assertIn(f"about {round(config['steps'] * tokens_per_step / 1e6)} million tokens in all", method)
        self.assertIn(f"learning rate {optim['lr']}", method)
        self.assertIn(f"gradient clipping at {optim['clip']}", method)
        self.assertIn(f"{optim['warmup']} linear warm-up steps", method)
        self.assertLess(optim["warmup"], config["steps"], "upstream's schedule only decays after the warm-up")
        self.assertLess(optim["lr_min_ratio"], 1e-3, "the claim says the decay ends at almost zero")
        for default in ("weight_decay", "beta1", "beta2", "scheduler"):  # the claim states lingua's defaults
            self.assertNotIn(default, optim)
        self.assertIn(f"still going {self.limit_seconds // 60} minutes after its launch is stopped", method)
        self.assertEqual(config["distributed"]["model_dtype"], "bf16")
        self.assertIs(config["distributed"]["compile"], False)
        self.assertIn("without torch.compile", method)

    def test_the_model_claim_states_the_reduced_config(self):
        model, claim = self.config["model"], self.claims["model"]
        count, hidden = parameters(model["dim"], model["n_layers"], BYTE_VOCABULARY)
        self.assertIn(f"{model['n_layers']} layers, width {model['dim']}, {model['n_heads']} attention heads, "
                      f"a {self.config['data']['seq_len']:,}-token context", claim)
        self.assertIn(f"hidden size {hidden:,}", claim)
        self.assertIn(f"a vocabulary of {BYTE_VOCABULARY} tokens", claim)
        self.assertIn(f"{count / 1e6:.1f} million parameters", claim)
        self.assertNotIn("weight_tying", model, "the claim says the embedding and the output layer are untied")

    def test_the_tokenizer_is_the_byte_tokenizer_which_needs_no_download(self):
        self.assertEqual(self.config["data"]["tokenizer"], {"name": "bytes"})
        self.assertIn("lingua's byte tokenizer", self.claims["data"])
        for file in ("job.sbatch", "prepare_data.py", "reduced_config.yaml"):
            text = (self.bundle / file).read_text()
            self.assertNotIn("download_tokenizer", text)
            self.assertNotIn("meta-llama", text)

    def test_the_data_claim_names_what_the_job_reads(self):
        data, loader = self.claims["data"], self.config["data"]
        for constant in ("DATASET", "REVISION", "FILE"):
            self.assertIn(self.prepare_constant(constant), data)
        row_groups = int(self.prepare_constant("ROW_GROUPS"))
        self.assertIn(f"The first {row_groups * 1000:,} documents", data)
        self.assertIn(f"the first {row_groups} of the file's 726 row groups", data)
        self.assertIn(f"sequences of {loader['seq_len']:,} tokens", data)
        self.assertIn(f"within a buffer of {loader['prefetch_size'] * loader['batch_size']:,}", data)
        self.assertEqual(list(loader["sources"]), ["fineweb_edu_10bt"])
        self.assertIn('"$run/data/fineweb_edu_10bt"', self.batch_script)
        self.assertIn('data.root_dir="$run/data"', self.batch_script)

    def test_the_outputs_and_observation_claims_state_the_reduced_config(self):
        config, outputs = self.config, self.claims["outputs"]
        self.assertIn(f"one record every {config['logging']['freq']} steps", outputs)
        self.assertIn(f"logged every {config['logging']['freq']} steps", self.claims["observation"])
        checkpoint = config["checkpoint"]
        self.assertEqual(checkpoint["dump"], checkpoint["eval"], "lingua saves at both periods and keeps the latest of each")
        self.assertIn(f"written every {checkpoint['dump']['every']} steps", outputs)
        self.assertEqual(checkpoint["dump"]["keep"], 1)
        self.assertIn("only the latest is kept", outputs)
        self.assertIn('dump_dir="$run/dump"', self.batch_script)
        self.assertIn(".venv-lingua", outputs)
        # What the faithful description says the job does not do.
        self.assertNotIn("eval", config)
        self.assertNotIn("probe_freq", config)
        self.assertIs(config["profiling"]["run"], False)

    def test_the_run_is_sized_for_half_an_hour_on_one_gpu(self):
        self.assertIn("#SBATCH --gres=gpu:1", self.batch_script)
        self.assertIn("#SBATCH --time=00:30:00", self.batch_script)
        self.assertIn("--nproc-per-node=1", self.batch_script)
        self.assertIn('timeout --kill-after=60 "$limit"', self.batch_script)
        self.assertLessEqual(self.limit_seconds + 60, 1800 - 8 * 60, "8 minutes for the environment and the data")

    def test_every_package_is_pinned(self):
        requirements = [line for line in (self.bundle / "requirements-reduced.txt").read_text().splitlines()
                        if line and not line.startswith("#")]
        for line in requirements:
            self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[0-9][0-9.]*$")
        self.assertIn("torch==2.7.0", requirements)
        self.assertFalse((self.bundle / "requirements.txt").exists(), "that name would replace upstream's file")
        self.assertIn("--no-cache-dir -r \"$snapshot/requirements-reduced.txt\"", self.batch_script)
        self.assertIn("pinned in requirements-reduced.txt", self.claims["data"])


if __name__ == "__main__":
    unittest.main()
