## Supervisor-attested writer exclusion contract

The new `omegaplus_engine.markets.supervisor` module verifies a signed,
short-lived supervisor assertion. It is an application contract, not a process
discovery or process termination implementation.

A trusted supervisor must:
- enumerate every process/instance capable of writing the legacy results,
  scheduler, statistics, or candidate database;
- stop or drain each instance and hold a control-plane fence that prevents
  restarts or new writers;
- bind the assertion to the exact maintenance token and monotonically
  increasing generation;
- include instance ID, worker kind, executable/build ID, host ID, and stopped
  state for every expected writer;
- sign the canonical payload with a protected key of at least 32 bytes.

The verifier rejects missing/extra/duplicate writers, identity/build mismatch,
non-stopped state, stale or expired assertions, token/generation mismatch,
invalid signatures, and absent process-start/write fencing. The returned
inventory digest is evidence metadata, not proof independent of the supervisor.

The signing helper is intended for a trusted supervisor adapter only. A
production adapter must obtain authoritative process inventory and enforce
the fence through the actual deployment platform. No such adapter is included
in this increment. Until one exists and is independently tested, the module
must not be treated as proof of process exclusion or used to authorize
migration. The existing worker-cycle handshake remains an additional barrier.

The local tests use deterministic in-process signing keys and fabricated
inventories solely to validate the contract. They do not establish production
supervisor capability.
