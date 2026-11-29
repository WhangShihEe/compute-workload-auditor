# Jobs run from a sealed, content-addressed bundle, not the shared filesystem

On a normal Slurm cluster a job only points at paths on shared storage, so code can be edited between audit and execution. Here, before submitting, the researcher seals their code into a bundle stored under its own SHA-256 digest in a bundle store, and submits a job carrying that digest. `job_submit` only checks that a well-formed digest is present and exists in the store (rejecting otherwise) and holds the job; it never reads or hashes code. The gatekeeper fetches the bundle by digest and re-verifies it before auditing, and the GPU node unpacks that same digest into a read-only snapshot and runs it from there, never from the researcher's home directory. The batch script itself is part of the bundle.

## Considered Options

- Hash the working directory inside `job_submit`: rejected, too slow for the controller and still open to edits after the hash.
- Run only pinned manifest commits: rejected, does not generalise beyond the dataset.

## Status

Amended by ADR-0013: the bundle → digest → snapshot shape stays, because it defines exactly what the description auditor inspected, but making it tamper-proof (re-verification, blocking access outside the snapshot, blocking job modification) is deferred.
