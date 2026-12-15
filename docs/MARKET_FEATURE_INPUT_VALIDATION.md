# Market-Specific Feature Input Validation

## Purpose
This increment adds a structural validation boundary between selected point-in-time observations and market-specific feature inputs. It does not generate features, predictions or model outputs.

## Current contract
Only \`over_2_5\` has an explicitly reviewed input contract because it is the sole research-status market in the current catalogue. Five numeric inputs are required:
- home goals-for average;
- home goals-against average;
- away goals-for average;
- away goals-against average;
- target competition goals-per-match average.

Inputs must use the declared team or competition scope and the team_statistics domain. Zero is valid; null is missing. Duplicate inputs, wrong scopes, non-numeric values and negative averages are rejected. Unmapped features are reported rather than silently used.

## Market lifecycle
Planned markets are rejected before feature validation. Their presence in the catalogue is not authorization to build a predictor or use a generic fallback. Each market needs its own reviewed input contract, target definition, settlement semantics and evaluation protocol.

## Phase and readiness boundaries
In-play odds and match events are excluded from this pre-match contract. A structurally complete input set returns valid=true but production_ready=false. This is not a source-rights approval, model-quality finding, calibration result or deployment gate. Source permissions and point-in-time evidence must already have passed upstream selection.
