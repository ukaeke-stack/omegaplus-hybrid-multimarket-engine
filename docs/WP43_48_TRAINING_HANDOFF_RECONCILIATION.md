# WP43.48 — Durable training handoff reconciliation

The discovery registry and training inbox are separate SQLite databases. They
cannot be committed atomically together. The recovery strategy is therefore
at-least-once:

1. Read pending eligible contract snapshots from the discovery registry.
2. Accept each full snapshot into the durable inbox. The inbox binds the stable
   contract identity to a canonical payload digest.
3. Only after inbox acceptance succeeds, acknowledge the producer queue row.
4. If the process stops between steps 2 and 3, the next reconciliation pass
   repeats step 2. Identical content is reported as already accepted; changed
   content under the same contract identity is rejected and left pending.
5. Failures record only a bounded exception-class code, never provider payloads
   or exception messages.

This closes the specific crash window between inbox acceptance and producer
acknowledgement. It does not provide a distributed transaction, exactly-once
training execution, or recovery of an observation that has not yet been
converted into a durable market contract. Observation processing remains a
separate at-least-once stage: its processor must idempotently persist the
contract and enqueue the handoff before the observation lease is acknowledged.

The helper is a callable recovery primitive, not yet a continuously running
production supervisor. Production wiring, multi-host coordination, protected
remote audit, and real provider ingestion remain outstanding.
