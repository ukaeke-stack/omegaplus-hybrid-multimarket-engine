# MODEL-33 — Provider failure recovery and integrity monitoring

## Scope

MODEL-33 adds an auditable incident representation, deterministic incident
fingerprinting, a provider-health assessment over MODEL-32 operational
observations, and a human-reviewed recovery decision.

## Failure policy

- Transient retrieval failures remain retryable only through MODEL-32's bounded
  retry planner.
- Permanent failures degrade the provider health assessment.
- Schema failures and data conflicts quarantine the source in the assessment.
- Incident IDs are unique within a fingerprint batch; duplicates fail closed.
- Insufficient observations cannot produce a healthy state.

## Recovery policy

A degraded or quarantined provider requires an explicit reviewer reference,
recovery evidence reference, and a configured number of consecutive successful
observations. Passing this gate yields only `recovered_reviewed` as an assessment.
It does not enable a source or alter `source_registry`. Any access change must
be a separate, explicitly authorized registry operation subject to existing
acquisition, training, and commercial-use permission gates.

## Non-goals and safety

No network calls, automatic retries, automatic reactivation, provider trust
promotion, model training, production forecasting, deployment, or wagering are
performed or authorized by this module. Health is operational monitoring, not
proof of provider authenticity, legal permission, or prediction quality.
