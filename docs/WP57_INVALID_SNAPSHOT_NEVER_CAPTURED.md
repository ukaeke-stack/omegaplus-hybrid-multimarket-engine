# WP57 — Reject invalid scheduled snapshots before evidence capture

## Change
Adds a scheduled-cycle integration test using a successful HTTP-style snapshot
whose market offer carries an observation timestamp outside the permitted age
window.

## Expected safety behavior
- The complete offer batch is validated before the evidence ledger is called.
- A stale offer causes provider quarantine pending reviewed recovery.
- No raw observation is persisted for the rejected snapshot.
- No market discovery or training eligibility is produced from that response.
- The poll is not recorded as successful.

## Scope
The test uses a deterministic in-process adapter and temporary SQLite stores.
It does not contact a live provider or establish provider licensing, API access,
or permission to retain any external data. Existing provider review and capture
authorization requirements remain in force.
