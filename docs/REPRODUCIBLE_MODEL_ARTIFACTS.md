# Reproducible research model artifacts

Fitted expected-goals, time-decayed Poisson and Dixon-Coles model parameters
can be stored in a deterministic JSON envelope with dataset and code provenance.
The artifact digest covers the canonical payload. Writes are atomic and
create-only; verification checks the digest, schema, lifecycle flags, model
family and required provenance.

A concrete source-control code version is required. Supply the exact commit
identifier rather than a moving branch name. Artifacts are always marked
research_only; promotion_eligible and deployment_authorized remain false.
Creating an artifact does not change the existing experiment registry or
approve a model.

SHA-256 is tamper-evident, not a digital signature. Hard-link installation
requires filesystem support and does not provide WORM storage, multi-host
locking or protection against a privileged actor replacing both file and hash.
