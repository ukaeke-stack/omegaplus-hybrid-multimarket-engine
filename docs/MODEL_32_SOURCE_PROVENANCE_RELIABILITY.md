# MODEL-32 — Independent source provenance and reliability

## Scope

MODEL-32 adds an immutable retrieval receipt, a deterministic evidence fingerprint,
an operational provider reliability diagnostic, and a bounded retry decision helper.
It builds on the existing provider catalog, source registry, permission gates, and
cross-provider reconciliation code rather than duplicating those registries.

## Evidence captured

Each receipt records the registered source identifier, provider record identifier,
UTC retrieval time, endpoint reference, SHA-256 of the exact retrieved bytes,
provider-identity evidence state/reference, and permission-review evidence
state/reference. A verified identity or reviewed permission state requires an
evidence reference. The digest proves byte identity only; it does not prove that
the provider is genuine or that the content is accurate.

## Reliability and quarantine

The operational score is available only after the configured minimum observation
count. It combines success rate (50%), schema-error-free rate (25%), and
conflict-free rate (25%). Excess schema-error or conflict rates mark a source
quarantined in the report. The score is not a predictive-performance metric,
legal assessment, or authenticity claim. It must not override source registry
permission gates.

## Failure handling

Only transient retrieval failures receive a bounded exponential-backoff retry
plan. Schema errors and cross-provider conflicts are not blindly retried; they
must be quarantined for inspection. Permanent failures stop and require review.
The helper returns a plan and performs no sleep, network request, or provider
re-enable action.

## Safety boundaries

- Existing acquisition, model-training, and commercial-use approvals remain
  separate and fail closed.
- Unknown identity or permission evidence remains unknown.
- Low observation counts produce no reliability score.
- No provider is autonomously enabled, trusted, or reactivated.
- No forecasting, production deployment, or wagering authorization is granted.
