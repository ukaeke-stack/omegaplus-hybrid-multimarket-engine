# WP46 — Failure-isolated provider discovery

## Implemented

- Treat each adapter/query pair as an independent discovery unit.
- Continue other searches when one adapter call fails.
- Discard the entire failed unit, including any candidates yielded before a malformed item.
- Classify failures using the existing provider failure policy: bounded-retry disposition for transient failures, quarantine for malformed/integrity inputs, and stop-and-review for authorization failures.
- Persist only candidates from successful units; failure metadata contains adapter ID, query, sanitized error code, and disposition, never exception text, response bodies, or credentials.
- A conflicting provider identity across successful sources fails the complete discovery cycle closed; no arbitrary source wins.

## Safety boundaries

A failure classified as retryable is not retried immediately by this intake layer. The next scheduled/manual discovery cycle may retry it under the existing bounded polling/retry policy. Authorization and integrity failures are not automatically retried. Discovery failures never become candidate evidence, do not approve providers, and do not enable polling or training.

## Validation required

Run the focused provider discovery and intake tests, then the complete test suite and CI. No production provider calls, credential provisioning, training activation, or wagering behavior is part of WP46.
