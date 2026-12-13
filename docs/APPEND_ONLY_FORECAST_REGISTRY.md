# Append-only forecast registry

## Scope

The registry persists forecasts emitted by the shadow-only orchestration layer.
Each row is one fixture × market × model-version × generation-time record.
Different markets remain separate records; a match-winner distribution cannot
be reused as an Over/Under or other market forecast.

## Immutability and idempotency

- Raw and calibrated probability distributions are stored separately.
- Forecast identity is deterministic over fixture, market, model version and
  generation timestamp. Exact retries are idempotent.
- Reusing an identity with different immutable content is rejected.
- Forecast rows are never updated or deleted by this API.
- Lifecycle changes are append-only events: shadowed, settled or voided.
  Settled and voided are terminal in this initial lifecycle contract.
- Settlement events require a non-empty evidence payload. The registry does
  not independently verify the result source or settlement rules.

## Temporal and safety gates

Generation must be timezone-aware and strictly before kickoff. Only bundles
explicitly marked not production-approved and per-market forecasts marked
shadow_candidate / production_eligible=false are accepted. This is a shadow
research registry, not a production betting feed.

## Adapter boundary and limitations

This implementation uses Python's standard-library SQLite adapter for durable
local persistence and tests. It is not yet a hosted multi-user database,
concurrent distributed writer, or operational production service. Bookmaker
result-source authentication, provider adapters, retention controls, and
database migrations for a hosted backend remain separate integration work. Event payloads record evidence
references supplied by the caller; they do not prove those references valid.

## Bookmaker snapshot linkage

Forecast records can now retain exact bookmaker quote snapshots through
`attach_quote_snapshot`. Each linked snapshot is stored separately with its
source, bookmaker, market, period, line, phase, quote time, retrieval time,
selection set and decimal prices. The adapter enforces fixture/market identity,
one exact snapshot timestamp, a complete expected selection set, and both
provider quote time and retrieval time no later than forecast generation.
Exact retries are idempotent; conflicting snapshot content is rejected.
In-play quotes are excluded from this pre-match linkage path.

The stored odds are evidence records, not proof that prices were executable or
that the provider timestamps are authentic. The expected selection set must
come from the market catalogue contract.

## Versioned result and settlement ledger

The registry also stores immutable, source-attributed score-result versions and
market settlement records. A result version carries a source record ID,
revision number, correction link, score by full-time/first-half period,
settlement timestamp and evidence reference. Corrections append a new revision;
they do not rewrite an earlier score or delete earlier forecast settlements.

A forecast can be settled only against the exact bookmaker quote snapshot
previously archived for that forecast. The supplied quote rows must match the
archived prices and selection set. The market-specific score settlement adapter
determines the winning selection; unsupported payout structures remain rejected.
Each correction produces a separate settlement record, allowing historical
settlement changes to be audited. The first settlement row and its lifecycle
event are committed in one SQLite write transaction.

The `source_verified` flag is an explicit caller assertion, not independent
verification by this library. Evidence references are stored but not fetched
or authenticated. This adapter does not certify official results, and it is
not yet a hosted operational settlement service.
