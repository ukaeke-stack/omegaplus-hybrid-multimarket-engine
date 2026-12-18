# WP43.46 — Cross-connection provider challenge consumption

## Change

Added a concurrency regression test that opens three independent SQLite registry connections to the same durable challenge database. Two separate worker threads attempt to consume the same exact issued challenge at the same time, synchronized at a barrier.

The test requires exactly one successful consumer, one rejected consumer, and a subsequent lookup through the third connection to report the challenge as already consumed.

## Security and correctness boundary

This validates the SQLite transaction/conditional-update behavior across independent connections in one host process. It is stronger than a sequential duplicate-call test, but it does not prove multi-host coordination, network-filesystem safety, distributed consensus, or production provider conformance. The implementation continues to rely on SQLite's local locking and durable database semantics.

No production provider transport, external credentials, key custody, live deployment target, or autonomous wagering is enabled.

## CI correction

The first CI execution exposed a test-harness threading error: SQLite connections were constructed on the main test thread and then used from worker threads, which SQLite correctly prohibits by default. The test now constructs and closes each independent registry connection inside its own worker thread. This preserves the intended cross-connection race without changing production thread-safety settings or weakening SQLite's safeguards. Corrective test commit: `3ecab9fcd5f63e34da6b226e8a0f8dd6614002f8`. CI for the correction is pending.


## WP43.47 — Cross-process contention verification

Added a process-isolated regression using two independently spawned operating-system processes. Each process opens its own SQLite registry connection, synchronizes at a process barrier, and attempts to consume the same issued challenge. The test requires one successful consume, one rejected consume, clean worker exits, and consumed-state visibility from the issuer connection.

This strengthens the evidence beyond threads within one process. It remains a same-host SQLite test: it does not prove multi-host coordination, network-filesystem safety, distributed consensus, crash consistency under power loss, or production provider conformance. CI is required before this work plan can be marked complete. The previous WP43.46 CI-pending sentence above is historical; WP43.46 subsequently passed dedicated push and pull-request CI and general Python CI on commit `540a026e9a6a1fd6a74e8ab1b555e187738d9eba`.
