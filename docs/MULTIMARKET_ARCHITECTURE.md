# Multimarket Registry and Prediction Contract

## Purpose

OMEGAPLUS is a standalone multi-market engine. Over 2.5 goals is the first specialist validation track, not the product boundary. The registry is an explicit capability declaration; it is not a promise that every listed market already has a trained model.

## Capability states

- `experimental`: implementation exists but is not production validated.
- `available`: enabled for use after data, calibration and evaluation gates pass.
- `planned`: declared in the target scope; no prediction may be emitted.
- `disabled`: intentionally unavailable.

The current Over 2.5 path is marked experimental. Other markets remain planned until their own specialist models and evidence exist. Corners require historical corner counts; cards require card and referee/discipline data; half-time markets require half-time scores. Full-time results cannot substitute for those labels.

## Shared contract

Every specialist model accepts a `PredictionRequest` and returns a `Prediction` carrying the match and market IDs, probabilities, generation timestamp, model identity/version, fit cutoff, dataset fingerprint and feature version. Model implementations remain market-specific behind the `PredictionModel` protocol.

Prediction metadata is deliberately traceable. Probability semantics are explicit: categorical and binary distributions must sum to one; event sets contain independently meaningful probabilities (for example, Over 0.5, Over 1.5 and Over 2.5) and are not incorrectly normalized together. A later integration layer must also record configuration fingerprints and calibration versions before production release.

## Coherent derived markets

When a joint score probability matrix is available, derive 1X2, double chance, goals totals, BTTS and correct-score probabilities from that same matrix. This prevents contradictory independently estimated probabilities. Double chance is calculated from 1X2; totals and BTTS are calculated from score cells.

A score matrix must be a normalized probability distribution. Its finite support must be selected and tail mass handled by the model that constructs it; this helper does not silently renormalize incomplete matrices.

## Current limits

- The common contract does not train models or ingest data.
- Registry status does not mean measured accuracy.
- Over 2.5 remains experimental until licensed historical data, calibration and leakage-safe walk-forward evaluation demonstrate acceptable performance.
- Asian/European handicap and winning-margin settlement conventions need explicit line/market parameters before a production interface is finalized.
- Corners/cards and half-time markets cannot be enabled until their required labels and point-in-time feature sources are available.
