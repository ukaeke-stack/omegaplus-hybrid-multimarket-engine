# Source-specific freshness policies

Different operations have different cadence and evidence semantics: fixture ingestion, result polling, provider account checks, and worker heartbeats must not share an implicit global threshold.

A policy is versioned and binds one source, operation, and exact scope to a positive integer threshold. It includes a timezone-aware validity window and evidence reference. Resolution is exact: there is no global default, scope inheritance, or cross-provider fallback. Missing or ambiguous policies fail closed.

A `provisional` policy is not an SLO or service guarantee. An `approved` policy requires explicit approver identity and approval reference. The repository ships no assumed provider thresholds; deployments must register policies only after collecting cadence evidence and recording the basis.

The registry only classifies an existing authoritative observation. It does not contact providers, read worker state, create telemetry, or infer health. Configuration states remain distinct from stale telemetry.
