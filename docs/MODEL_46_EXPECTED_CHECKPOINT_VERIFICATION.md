# MODEL-46 — Independent expected-checkpoint verification

Adds a read-only recovery verifier that compares the supplied archive history
with an independently retained expected-latest signed checkpoint. It requires
the expected envelope to verify cryptographically and against the exact local
audit-chain prefix, and requires it to be present as the latest item in the
supplied history. Missing, stale, empty, reordered, or invalid histories fail
closed with stable issue codes.

The independent expected envelope must be obtained from a separately
administered retention boundary or trusted monitor. If an operator supplies an
expected value copied from the same potentially truncated archive, the check
does not detect omission. This module does not fetch remote archives, manage
keys, establish timestamp authority, repair records, or deploy monitoring.
