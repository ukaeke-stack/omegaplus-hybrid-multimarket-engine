# Rolling-origin comparison of expected-goals models

The `evaluate_goal_models_walk_forward` evaluator compares two independently
refitted goal-rate estimators in sequential evaluation windows:

- Unweighted venue-split expected goals.
- Exponentially time-decayed venue-split expected goals.

At each window boundary, both estimators are fitted using only fixtures whose
kickoff and result-retrieval timestamps are strictly earlier than that boundary.
Fixtures inside the window are held out. Each fitted model produces expected
home and away goals, which are converted to probabilities with the independent
Poisson goal model.

## Reported markets

- Full-time 1X2.
- Over 2.5 total goals.
- Both teams to score.

Each market reports log loss and Brier score. The report also includes the
difference (time-decayed minus unweighted); negative values indicate a lower
score for the time-decayed model.

## Guardrails

- Duplicate match IDs, naive timestamps, impossible result chronology, invalid
  goals, and overlapping evaluation windows are rejected.
- Minimum training and evaluation sample gates prevent small windows from being
  presented as scored.
- Test-window outcomes are not used to fit either estimator.
- The evaluator does not tune the half-life. Any tuning must occur inside
  training/validation data, leaving final test periods untouched.

## Limitations

This is an initial comparison framework, not evidence that time decay is
superior. The independent Poisson model does not correct low-score dependence.
The comparison does not establish betting profitability, closing-line value,
or bookmaker-market value. Data-source provenance and completeness remain
separate audit requirements. Promotion should require repeated multi-season
improvement, calibration checks, and robust performance across competitions.
