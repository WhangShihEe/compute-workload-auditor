# Monorepo, with dataset repos pinned rather than vendored

Everything for the prototype (Slurm plugin, gatekeeper, auditor stack, web page, deploy scripts) lives in one repo with one GitHub Issues tracker and no submodules. Per-machine setup is one script per role in `deploy/roles/{submit,controller,gpu-node,auditor}.sh`. The dataset codebases are third-party repos pinned by URL + commit in `datasets/manifest.yaml` and cloned on demand, not vendored or submoduled: they are large, have their own licences, and only the pinned commit matters for reproducibility.
