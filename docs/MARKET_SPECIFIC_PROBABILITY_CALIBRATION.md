# Market-specific probability calibration

The calibration layer is bound to the authoritative market catalogue. A calibration
run accepts one market ID and uses the catalogue's declared outcome order as the
integer-label mapping. Binary and categorical markets are supported; overlapping
event-set markets are rejected because their outcomes are not mutually exclusive.

## Method

The current implementation uses one scalar temperature per market contract.
Temperature is fitted by minimizing multiclass log loss on an earlier calibration
block, then frozen and applied to a later untouched test block. It reports raw and
calibrated test log loss, multiclass Brier score, and accuracy with their deltas.

The evaluator requires timezone-aware period boundaries and enforces
calibration_end_utc < test_start_utc. It also enforces catalogue outcome width and
minimum calibration sample size. These checks prevent several common contract
mistakes, but caller-supplied period metadata is not independent proof of point-in-
time availability.

## Important limits

- Calibrate each market ID and line independently. Do not transfer a temperature
  from Over 2.5 to another total line, 1X2, BTTS, team totals, or correct score.
- Temperature scaling cannot repair ranking errors, missing outcomes, data leakage,
  wrong settlement, or distribution shift.
- The default minimum of 20 calibration rows is a software guardrail, not a claim
  of statistical sufficiency. Rare classes need substantially more observations.
- Do not fit on the final test block. Repeat the procedure over multiple rolling
  origins and retain each frozen calibration period and model version.
- Calibration improvements do not establish positive expected value or
  profitability. Compare against timestamp-matched, margin-adjusted bookmaker
  baselines on the same fixtures and market contracts.
- Event-set markets, pushes, voids, dead heats, Asian quarter-lines, and split
  payouts remain outside this evaluator.

No market lifecycle status is promoted by this implementation. It adds a
reproducible evaluation primitive, not a production-ready betting signal.
