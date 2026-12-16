# MODEL-22 — Continuous-learning trigger

## Scope

MODEL-22 adds an evidence-gated trigger for proposing a new training cycle when
an immutable training-partition snapshot contains enough additional eligible
examples and the configured minimum interval has elapsed.

The trigger consumes only snapshot metadata for the training partition. It
does not load validation, test, or protected holdout outcomes. Each snapshot
is fingerprinted and binds its market, feature version, label schema, training
partition fingerprint, source-audit fingerprint, cutoff, generation time, and
cumulative example count.

## Decision rules

A proposal is emitted only when all of these conditions hold:

- Previous and current snapshots pass fingerprint and schema validation.
- Market, feature version, and label schema remain unchanged.
- The current snapshot and training cutoff are strictly newer.
- The training-partition fingerprint changes and cumulative examples increase.
- New examples meet the configured minimum.
- The minimum elapsed interval between snapshots is satisfied.

The SQLite registry stores proposal evidence idempotently and prevents ordinary
updates and deletions with database triggers.

## Safety boundary

This component proposes a retraining cycle only. It does not materialize data,
fit or evaluate a model, select a champion, activate forecasting, or deploy.
A passing software test validates trigger behavior, not predictive performance.
Source rights, data representativeness, point-in-time correctness, and
independent holdout protection remain separate gates.
