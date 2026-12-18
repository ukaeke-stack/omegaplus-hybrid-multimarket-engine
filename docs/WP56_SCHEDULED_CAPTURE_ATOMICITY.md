# WP56 — Scheduled capture atomicity

## Change
Adds a scheduled-cycle regression test that injects a database failure on the
second row of a multi-record provider response. The test verifies that the
SQLite batch transaction rolls back the first row, the scheduler records a
retryable capture failure, and no offer from that response reaches discovery.

## Safety properties exercised
- A response batch is all-or-nothing in the observation ledger.
- A failed capture is not counted as a successful provider poll.
- Offers from a response whose evidence could not be committed are excluded
  from discovery and the downstream training enqueue path.
- The failure is classified for bounded retry rather than silently discarded.

## Scope
The test uses a deterministic in-process adapter and a temporary SQLite
database. It does not contact or certify a live provider, validate provider
licensing, or authorize polling any real source. Existing candidate approval,
rights review, allowlisting, and capture authorization remain mandatory.
