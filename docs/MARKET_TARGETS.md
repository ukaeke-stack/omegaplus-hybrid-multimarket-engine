# Canonical full-time market targets

The canonical v2 dataset can now derive deterministic supervised labels from
verified final scores through `omegaplus_engine.models.market_targets`.

Supported target families:

- Full-time 1X2 and double chance.
- Both teams to score.
- Correct score and odd/even total goals.
- Match total goals over/under 0.5, 1.5, 2.5, 3.5 and 4.5.
- Home and away team goals over/under 0.5, 1.5 and 2.5.

All over/under comparisons use strict greater-than / less-than semantics.
The supported lines are half-goal lines, so there is no push state. Labels are
derived from completed scores and must never be used as pre-match input
features. The target module intentionally does not derive half-time, corners,
cards, player props or other outcomes absent from full-time score data.

These labels are target definitions only. They do not establish that any
specialist model has been trained, calibrated or validated. Training still
requires eligible licensed historical data, chronological splits and
out-of-sample evaluation.
