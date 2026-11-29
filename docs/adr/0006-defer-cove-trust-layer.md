# Cove trust layer is deferred to the end of the build

Attestation, TEEs, and audit certificates will come from Cove (github.com/covehub/cove), added only after the end-to-end pipeline works. No TEE or certificate work happens before then. ADR-0005 keeps the auditor in a shape that makes this a drop-in step rather than a rewrite.

## Consequences

Cove's reference implementation deploys workflows to Phala Cloud GPU TEEs (H200), not to Jarvis Labs, so adopting it means moving the sealed description-auditor stack onto Phala. Cove's public certificate of every audit run is also the intended defence against description shopping: every attempt against the same code becomes publicly visible.
