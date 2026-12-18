# WP60 — Poll audit field validation

## Change
Provider polling success/failure and quarantine audit events now validate actor, reason-code, and error-code values as non-empty strings of at most 120 characters. Values are trimmed before persistence. Overlong values are rejected instead of silently truncated, and invalid values are rejected before a lease is released or quarantine state is changed.

This keeps audit records bounded and prevents distinct supplied values from collapsing into the same truncated audit value.

## Verification
Regression tests cover missing, blank, non-string, and oversized values; normalization; and preservation of lease/quarantine state when validation fails.

No live provider, external identity service, or production deployment is exercised.
