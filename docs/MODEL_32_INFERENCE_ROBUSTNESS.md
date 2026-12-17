# MODEL-29 — Cluster-aware paired holdout evaluation

## Scope

Adds a separate research evaluator for Over 2.5 full-time-goals predictions. It accepts a verified MODEL-26 holdout manifest, paired baseline/candidate probabilities, and an exact fixture-to-cluster mapping. It does not alter MODEL-28's fixture-level evaluator.

## Method

- Computes paired Brier-loss improvement per fixture (baseline loss minus candidate loss).
- Resamples whole clusters with replacement for a 90% percentile bootstrap interval. All fixtures in a sampled cluster remain together.
- Performs a one-sided sign-flip test at the cluster level, applying one random sign to each cluster's aggregate paired contribution.
- Requires at least 100 holdout fixtures and 20 declared clusters by default; iteration counts are at least 1,000.
- Fingerprints all inputs affecting the deterministic random seed and the returned report.

## Assumptions and limitations

The caller must define clusters before inspecting holdout outcomes. Competition-season blocks are a possible design, not a universally correct one. The cluster bootstrap assumes clusters are exchangeable sampling units. The sign-flip test additionally assumes independent, sign-exchangeable cluster-level null contributions. Paired predictions alone do not establish these assumptions.

Fixtures may remain dependent across competition-season clusters through shared teams, managers, weather, calendar periods, or common shocks. This implementation is not multiway-cluster robust. If cross-cluster team dependence is material, use a predeclared multiway or temporal-block design and an appropriate inference method rather than interpreting these intervals as calibrated.

The existing MODEL-26 manifest schema has no cluster field. This module therefore accepts a separate caller-supplied mapping and verifies exact fixture coverage, but cannot authenticate cluster provenance, independence, or that assignments were fixed before holdout inspection.

## Safety boundary

No provider authentication, data-rights verification, label audit, preregistration timestamp proof, training, champion selection, forecasting activation, or deployment is performed. Synthetic tests validate software behavior only; they do not demonstrate predictive superiority on real football data.


## MODEL-31 integration

The evaluator now accepts MODEL-30 fixture dependency records directly through the dependency_fixtures argument. It builds transitive components from shared teams, competition-season IDs, and time blocks, requires exact holdout fixture coverage, fingerprints the component mapping into the evaluation seed and report, and rejects simultaneous use of an independent caller mapping.

If this conservative grouping yields fewer than the configured minimum number of components, evaluation stops. Do not split components to force a statistical pass.


## MODEL-32 — Statistical inference robustness checks

Adds deterministic Monte Carlo regression coverage for the clustered sign-flip decision under a symmetric zero-effect null, unequal cluster sizes, and rejection when fewer than the configured minimum independent units are available.

The null simulation uses 80 seeded replications and a deliberately broad 15% false-positive ceiling. It is a regression alarm, not a precise estimate of nominal 5% calibration. It does not validate bootstrap interval coverage, arbitrary dependence structures, or real-world football data. Unequal cluster-size checks verify execution and reporting, not statistical validity under informative cluster size.
