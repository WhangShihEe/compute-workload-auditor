# The verdict is public; the audit trace is confidential by default

The description auditor's output is split in two. The **verdict** (overall approve/reject/uncertain, a result per claim, and the verified description) is what leaves the sealed stack and may be published or attested. The **audit trace** (file:line evidence and reasoning) can quote the code, which would leak the IP the whole design is meant to protect, so it is only disclosed when trace disclosure is switched on. It is on for this build, because every dataset codebase is public and the trace is essential for debugging the auditor; it must be off for any deployment on private code.

A withheld trace also limits how much an adversary learns from a rejection when trying wordings against the same code.

When this moves onto Cove, the certificate result schema must carry only the verdict. Cove's own benchmark demo puts the model's `reasoning` into its public certificate, which is what this decision rules out.
