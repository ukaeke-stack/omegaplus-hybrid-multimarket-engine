# WP46 — Provider snapshot conformance boundary

## Implemented

The ledger-enabled provider adapter contract now fails at snapshot construction unless:

- Every market offer is a typed `ProviderMarketOffer`.
- Every offer belongs to the provider named by the captured response.
- Every offer has a source-provided, timezone-aware observation timestamp.
- External market IDs are unique within the snapshot.
- Every offer's external market ID maps to a record ID present in that exact response envelope.

This prevents an adapter from combining offers from separate responses, leaving timestamp provenance unresolved until a later scheduler stage, or creating ambiguous duplicate offer identities within one captured response.

## Failure behavior

Invalid snapshots raise a validation error before the scheduler can capture the response or admit offers into market discovery. The scheduled cycle's existing provider failure policy then quarantines integrity failures and excludes that cycle from discovery/training evidence.

## Scope and limitations

This is a conformance boundary, not a live provider integration. It does not prove that a provider's timestamps or record IDs are truthful; provider-specific adapters still need contract tests against documented API behavior and authorized credentials. Provider approval, capture authorization, allowlisting, bounded polling, and training gates remain independent requirements. No bookmaker account access or wagering is involved.
