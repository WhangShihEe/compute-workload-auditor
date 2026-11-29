# The auditor is a sealed, Cove-ready Compose stack

The auditor ships as a Docker Compose stack of two services, `vllm` and `auditor`, with images pinned by digest. The `auditor` reads `/in` (the bundle, `manifest.json`, `plan.yaml`) read-only, writes only `/out/verdict.json`, has no network access except `MODEL_URL`, runs unprivileged, and uses deterministic decoding. It knows nothing about Slurm: the gatekeeper adapts between Slurm and this file-in/file-out contract. This is the shape Cove expects, so the stack can later move into a TEE without changes, and the same inputs should reproduce the same verdict.

## Status

Amended: "deterministic decoding" means the model's recommended sampling with a fixed per-audit seed and vLLM batch invariance (`VLLM_BATCH_INVARIANT=1`), not greedy decoding, which Qwen models are not tuned for. The promise is: same bundle, seed, image and GPU type → same verdict. vLLM's batch invariance is beta; bit-exact reproducibility is not checked in this build. Independently, a verdict must not depend on the seed: across k=3 seeds the verdict should agree, and a flip is a finding against the auditor, not noise to average away.
