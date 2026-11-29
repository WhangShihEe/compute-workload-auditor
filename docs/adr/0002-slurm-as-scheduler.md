# Slurm is the scheduler; Kubernetes is future work

The training-cluster sandbox uses Slurm because it is the scheduler most research labs actually submit training jobs through, and its `job_submit` plugin and hold/release primitives give us a clean interception point. Kubernetes (admission webhooks) is a plausible second target but is explicitly out of scope for this build.
