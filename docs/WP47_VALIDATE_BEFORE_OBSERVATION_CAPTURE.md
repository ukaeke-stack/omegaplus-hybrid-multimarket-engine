# WP47 — Validate Before Observation Capture

## Change
The scheduled discovery cycle now validates every offer in a provider response before appending that response to the observation ledger.

The previous ordering captured a successful HTTP response before checking offer identity, source authorization, timestamp presence, staleness, and future skew. A response that later failed those checks could therefore remain in the evidence ledger despite being excluded from discovery and training.

## New invariant
A provider response is committed to the observation ledger only after the entire normalized offer batch passes:
- provider identity consistency;
- source authorization flags;
- source timestamp presence and timezone awareness;
- configured staleness and future-skew limits.

The capture still uses the exact raw response envelope and the local post-fetch capture instant. Rights and allowlist checks remain enforced by the capture boundary. No provider timestamp is synthesized.

## Failure behavior
If any offer fails validation, the whole response is excluded from discovery and no observation rows from that response are appended. The existing provider failure classifier and retry/quarantine policy remain responsible for handling the error.

## Scope and limitations
This is an ordering/integrity correction, not a live provider integration. It does not establish that a provider's claimed IDs or timestamps are truthful; provider-specific adapter tests and independently documented API contracts remain necessary. It does not grant new data rights, approve candidates, activate polling, promote models, or authorize wagering.
