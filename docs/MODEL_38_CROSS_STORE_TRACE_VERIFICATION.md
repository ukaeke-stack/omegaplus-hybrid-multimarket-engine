# MODEL-38 — Cross-store forecast trace verification

## Scope
Adds a read-only verification report across the MODEL-35 integrity audit
ledger and MODEL-37 durable forecast trace store.

## Checks
- Loads and verifies both complete SHA-256 chains using their existing stores.
- Confirms every forecast trace still resolves to an integrity audit event.
- Reports trace, unique forecast and audit-event counts.
- Fails closed with stable issue codes if either store cannot be loaded or a
  cross-store reference is missing.
- Avoids exposing database paths or raw exception messages in the report.

## Boundaries
This is an integrity/reference check, not forecast-performance validation.
It does not fetch evaluation manifests, validate external evidence contents,
change forecasts, alter provider permissions, promote models, deploy releases,
or place wagers. SQLite trigger limitations and external backup/signing
responsibilities remain unchanged.
