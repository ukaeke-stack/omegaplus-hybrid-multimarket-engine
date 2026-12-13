# Coherent goal-market probability baseline

## Scope

`goal_market_probabilities` turns two upstream expected-goals rates into a single internally coherent full-time score distribution. It derives 1X2, draw-no-bet, BTTS, multiple full-time total-goal lines, home/away team-goal lines and the ten most probable exact scorelines.

The function is a transparent independent-Poisson statistical baseline. It does not estimate expected-goals rates, train a model, ingest live data, or create approved production predictions. Over/under probabilities are calculated from the same total-goals distribution; 1X2, BTTS and scorelines are calculated from the same home/away score grid. This avoids treating correlated markets as unrelated guesses.

## Numerical controls

- Supports a zero-goal rate.
- Rejects non-finite, negative and implausibly large rates.
- Uses an adaptive Poisson probability-mass cutoff and reports omitted tail mass.
- Exposes the covered score-grid probability mass for audit.
- Does not fabricate a draw-no-bet probability when both teams have zero expected goals.

## Important model limitations

Independent Poisson assumes home and away goals are conditionally independent given their rates. Real football scores can exhibit low-score dependence, team-strength uncertainty, red-card/game-state effects and competition-specific dispersion. A later model comparison should include a Dixon-Coles low-score adjustment and over-dispersed alternatives, with all candidates evaluated on the same chronological folds. Do not promote any model on training fit alone.

Half-time, corners and cards are intentionally excluded: they need separate time-window or event-count models and governed target data.
