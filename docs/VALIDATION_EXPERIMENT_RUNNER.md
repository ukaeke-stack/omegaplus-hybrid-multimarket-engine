# Validation experiment runner

`run_validation_experiment` is the orchestration layer for a parameter grid.
Supply historical training records, one validation fixture collection, and
named candidate configurations. Each candidate is forecast against the same
fixtures through the leakage-aware expanding walk-forward runner. The selected
candidate is ranked by a single declared binary-market objective (log loss or
Brier score), and the selected configuration and fixture IDs are returned.

Example candidate grid:

- Poisson reference: `{"model_name": "poisson"}`
- Dixon-Coles: `{"model_name": "dixon_coles", "rho": -0.05}`
- Hybrid: `{"model_name": "hybrid", "rho": -0.05, "dixon_coles_weight": 0.5}`

Use caller-supplied grids rather than assuming any rho or ensemble weight is
optimal. Run separate experiments for separate markets; do not combine scores
from different targets into one uncalibrated objective.

## Important timestamp limitation

The current canonical match schema calls its timestamp
`retrieved_at_utc`. This records when the data was retrieved, not necessarily
when the result first became publicly available. The walk-forward runner
conservatively requires that timestamp to precede the later kickoff. This is
safe against leakage but may exclude valid historical rows when an archive was
imported in bulk after the matches. Before using bulk historical imports for
credible backtests, add a separately sourced `result_available_at_utc` field
(or an audited availability proxy) and retain `retrieved_at_utc` strictly as
data provenance. Never relabel a bulk import timestamp as result availability.

## Final test protocol

This runner accepts validation fixtures only. After choosing a configuration,
freeze its parameters and run the final chronological test window separately
with no further tuning. Record the exact data snapshot, validation boundaries,
candidate grid, objective, selected parameters, and test metrics. A validation
winner is not proof of generalization or profitability.
