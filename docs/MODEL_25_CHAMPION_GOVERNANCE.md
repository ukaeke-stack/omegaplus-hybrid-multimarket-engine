# MODEL-25 — Champion approval and rollback governance

## Purpose

Record explicit, scoped operator decisions for champion selection and rollback.
Champion approval verifies the complete MODEL-24 report fingerprint and
requires the report's candidate-model fingerprint and evidence fingerprint to
match the model and evidence named in the approval event.

## Decision types

- `approve_champion`: requires a valid, fingerprint-verified MODEL-24 report
  with `validation_passed=true`, exact model/evidence binding, and the
  `champion_selection_only` scope.
- `approve_rollback`: binds the currently designated champion to a distinct
  rollback target and requires the exact `rollback_only` scope.

Events are fingerprinted, idempotent by event ID, stored append-only, and
linked in a hash chain. Registry reads re-verify event content and chain links.

## Hard boundaries

This is a decision-recording layer, not an identity or authorization provider.
The approver identifier and explicit authorization attestation are caller
supplied. The module cannot authenticate the approver or independently verify
the underlying evidence package.

Recording an approval does not switch a champion, execute a rollback, fit a
model, activate forecasting, or deploy software. Forecasting and production
deployment remain separate authorization gates.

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
