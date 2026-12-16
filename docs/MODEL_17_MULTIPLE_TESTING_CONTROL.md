# MODEL-17 — Multiple-testing control for candidate evaluation

## Purpose
Use Holm–Bonferroni step-down adjustment when several pre-specified candidate
hypotheses are tested against a common evaluation protocol. This controls the
family-wise error rate under valid input p-values and is less conservative than
the single-step Bonferroni procedure while remaining valid under arbitrary
dependence among tests.

## Required protocol
1. Define and record the complete hypothesis family, candidate IDs, primary
   metric, direction, test method, evaluation window, and family alpha before
   inspecting holdout outcomes.
2. Freeze every candidate and the common eligible fixture cohort. Do not tune
   model features, thresholds, calibration, or candidate membership on the
   final holdout.
3. Compute one valid p-value per registered hypothesis using the pre-specified
   paired test. A descriptive score difference or bootstrap confidence interval
   is not itself a p-value.
4. Pass the complete p-value family to
   `holm_adjust_pvalues`; retain all hypotheses, including unfavourable ones.
5. Report raw and adjusted p-values, effect sizes, uncertainty intervals, sample
   counts, data fingerprints, and protocol version together.
6. Treat rejection as evidence against a specified null only. It does not
   establish practical importance, robust future performance, profitability,
   or permission to deploy.

## Implementation boundary
The utility validates and adjusts supplied p-values. It does not generate
statistical tests, verify source provenance, enforce an external preregistration
timestamp, compare model performance itself, select a champion, or authorize
forecasting or production. Synthetic tests verify arithmetic and validation
only; they are not football prediction evidence.

## Open evidence requirements
A complete candidate-selection decision still requires independently sourced
historical fixtures, point-in-time feature snapshots, frozen candidate
probabilities, a genuinely untouched chronological evaluation cohort, a
pre-registered test family, and a prospective evaluation plan.
