# MODEL-25 — Champion approval and rollback governance

## Purpose

Record explicit, scoped operator decisions for champion selection and rollback.
Events bind the decision to immutable model and evidence fingerprints, an
approver identifier, timestamp, reason, and a narrow authorization scope.

## Decision types

- `approve_champion`: requires a passing MODEL-24 validation report fingerprint
  and the exact `champion_selection_only` scope.
- `approve_rollback`: binds the currently designated champion to a distinct
  rollback target and requires the exact `rollback_only` scope.

Events are fingerprinted, idempotent by event ID, stored append-only, and
linked in a hash chain. Registry reads re-verify the chain and event content.

## Hard boundaries

This is a decision-recording layer, not an identity or authorization provider.
The approver identifier, explicit authorization attestation, evidence
fingerprint, and validation outcome are supplied by the caller. The module
cannot authenticate the approver, independently verify the evidence package,
or establish that a real-world authorization was granted.

Recording an approval does not switch a champion, execute a rollback, fit a
model, activate forecasting, or deploy software. There is deliberately no
activation or deployment API in this module. Forecasting and production
deployment remain separate authorization gates and must not be inferred from
champion-selection or rollback approval.

## Evidence required before real use

A defensible decision requires independently reproducible evaluation on
authorized historical football fixtures, point-in-time features and settled
labels; verified preregistration and protected holdout lineage; a passing
MODEL-24 report; a reviewable evidence package; and an authenticated approval
process outside this module. Synthetic tests only verify software behavior.

## Status

Research-only governance infrastructure. No champion has been selected or
changed by this component. No rollback, forecasting activation, or production
deployment has been executed.
