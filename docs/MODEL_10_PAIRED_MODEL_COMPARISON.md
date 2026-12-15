# MODEL-10 — Paired statistical comparison

## Scope
MODEL-10 consumes only the scored-row output from MODEL-08 validation for Over 2.5. It compares per-match candidate losses (fitted Dixon–Coles rho) with the rho=0 baseline, using the exact same point-in-time expected-goals inputs.

## Methods
- Paired percentile bootstrap of match-level Brier-score and log-loss reductions.
- Two-sided paired sign-flip Monte Carlo permutation diagnostic.
- Candidate-better match fraction and tie fraction.
- Fixed random seed for reproducibility.

Positive loss reduction means the candidate's loss is lower than the baseline. The bootstrap interval is over paired validation observations. The sign-flip test evaluates a zero-centered paired-difference null under exchangeability/symmetry assumptions.

## Governance
The evaluator requires a MODEL-08 validation-only artifact, Over 2.5 scope, unique match IDs, minimum sample size and explicit no-test/no-promotion flags. It does not read the final test partition and cannot authorize forecasting or production.

## Limitations
These are validation inference diagnostics, not causal evidence. Bootstrap intervals do not quantify model-parameter uncertainty. The sign-flip test assumptions may not hold for all match populations. The comparison isolates rho's incremental contribution; it does not test whether the upstream expected-goals model is competitive. No bookmaker benchmark, untouched test-set evaluation, model selection or promotion is included. Synthetic tests establish implementation behavior only; no real-world dataset evaluation is claimed.


## Artifact integrity hardening

The comparison adapter now recomputes the MODEL-08 canonical SHA-256 evidence
fingerprint before consuming the artifact. It also verifies that each row's
Brier score and log loss agree with its probability and binary outcome, that
the declared sample size matches the scored rows, and that the training /
validation separation flag is explicitly false.

The fingerprint is an integrity checksum, not a digital signature: it detects
accidental or uncoordinated payload changes but does not prove who produced the
artifact. Independent provenance and access controls remain necessary.
