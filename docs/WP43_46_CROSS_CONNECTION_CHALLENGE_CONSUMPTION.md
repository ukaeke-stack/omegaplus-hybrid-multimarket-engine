# WP43.46 — Cross-connection provider challenge consumption

## Change

Added a concurrency regression test that opens three independent SQLite registry connections to the same durable challenge database. Two separate worker threads attempt to consume the same exact issued challenge at the same time, synchronized at a barrier.

The test requires exactly one successful consumer, one rejected consumer, and a subsequent lookup through the third connection to report the challenge as already consumed.

## Security and correctness boundary

This validates the SQLite transaction/conditional-update behavior across independent connections in one host process. It is stronger than a sequential duplicate-call test, but it does not prove multi-host coordination, network-filesystem safety, distributed consensus, or production provider conformance. The implementation continues to rely on SQLite's local locking and durable database semantics.

No production provider transport, external credentials, key custody, live deployment target, or autonomous wagering is enabled.
