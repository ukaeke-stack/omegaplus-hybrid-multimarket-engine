# Historical dataset readiness

TRAINING-05 adds a policy-driven, read-only readiness report over the materialized
research dataset. It requires matching dataset fingerprints and passing
TRAINING-03 quality and TRAINING-04 integrity reports. Each split is checked
against caller-supplied minimum example, competition, unique-team, calendar-year,
and distinct feature-source counts, plus maximum unknown-competition rate and
minimum feature-provenance coverage.

No universal thresholds are hard-coded: the caller must choose and justify the
policy for the intended research question. The report uses only fields present
in the materialized schema. Country metadata is absent; competition-specific
season continuity cannot be inferred from calendar year; source reliability and
freshness are not represented and are not assessed.

A passing result is a historical-data coverage assessment only. It does not
verify the truth of upstream sources, legal rights, population
representativeness, predictive value, or model suitability. It does not
authorize training, evaluation, forecasting, or production deployment.
