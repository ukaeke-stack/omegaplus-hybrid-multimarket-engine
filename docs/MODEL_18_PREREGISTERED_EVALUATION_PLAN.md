# MODEL-18 — Pre-registered candidate evaluation plans

## Purpose
Create a deterministic, immutable plan contract before a chronological holdout
window begins. The plan fingerprints the declared candidate family, candidate
artifacts, dataset snapshot, primary metric, paired test method, evaluation
window, and family-wise error threshold.

## Required operating sequence
1. Build and verify the canonical historical dataset snapshot and its SHA-256
   fingerprint. Preserve original provider files and import manifests.
2. Freeze each candidate artifact and record its artifact fingerprint.
3. Declare the complete candidate family, baseline, primary metric, paired
   test method, holdout start/end, minimum sample size, and family alpha.
4. Create the plan with a registration timestamp strictly before holdout start.
5. Persist the plan and fingerprint in an append-only audit store before
   accessing or inspecting holdout outcomes.
6. Evaluate every registered candidate on the same eligible fixtures and retain
   every registered hypothesis, including unfavourable outcomes.
7. Apply MODEL-17 Holm adjustment only to valid p-values from the pre-specified
   tests. Report effects, uncertainty, raw/adjusted p-values and data lineage.

## Scope and limitations
The plan object is frozen in memory and has a deterministic fingerprint. This
does not prove the caller's timestamp is truthful, establish that holdout data
was not previously inspected, or prevent a caller from creating a new plan
after seeing results. Operational immutability requires external append-only
storage, access controls, and an independently auditable timestamp.

Candidate and dataset fingerprints identify byte-level artifacts only. They do
not establish source correctness, completeness, licensing, or point-in-time
feature validity. The module does not fit models, run statistical tests, adjust
p-values, select a champion, or authorize forecasting or production.

Synthetic tests validate contract mechanics only; they are not model-performance
evidence. No football accuracy or profitability claim is made.
