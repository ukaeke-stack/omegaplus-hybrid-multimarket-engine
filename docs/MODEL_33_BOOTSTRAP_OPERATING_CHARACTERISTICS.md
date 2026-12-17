# MODEL-33 — Bootstrap operating-characteristic simulation

## Scope

Adds a deterministic-seed Monte Carlo diagnostic for the clustered percentile-bootstrap interval used in the Over 2.5 paired holdout evaluator. It measures empirical interval coverage under a zero-effect simulation and positive-detection rate under a specified alternative.

## Data-generating process

- Cluster sizes are fixed to an explicitly supplied profile.
- Each cluster receives an independent Gaussian random intercept.
- Each fixture receives independent Gaussian noise within its cluster.
- The true fixture-level mean effect is common across clusters.
- Each simulated dataset is evaluated with a percentile bootstrap that resamples whole clusters, retaining all fixtures within each sampled cluster.
- A positive detection occurs only when the two-sided interval lies entirely above zero.

## Interpretation

Coverage is the proportion of simulated intervals containing the known effect. Positive-detection rate is the proportion of intervals entirely above zero. Both are Monte Carlo estimates and vary with cluster count, cluster-size profile, variance parameters, confidence level, and iteration counts.

The test suite uses broad regression bounds. These are not formal acceptance thresholds for real-world inference and do not establish exact nominal coverage. Power comparisons are conditional on the stated Gaussian model.

## Limitations

The simulation does not model arbitrary team, competition, season, calendar, weather, or shared-shock dependence. It assumes independent Gaussian cluster effects, fixed cluster sizes, and independent within-cluster noise. It does not address informative cluster size, non-Gaussian tails, multiple testing, model selection on holdout data, or multiway clustering.

The results cannot establish that real dependency components are independent, that data are authentic or licensed, or that labels are correct. Synthetic results are software and methodology diagnostics only.

## Safety boundary

Research-only. No model training, champion selection, forecasting activation, or production deployment is performed or authorized.
