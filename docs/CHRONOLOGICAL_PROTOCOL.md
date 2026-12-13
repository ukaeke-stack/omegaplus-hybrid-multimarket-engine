# Chronological development and model evaluation protocol

## Time partitions

`chronological_partitions` creates three disjoint windows:

- Training: kickoff strictly before `training_end_utc`.
- Validation: kickoff on/after the training boundary and strictly before
  `validation_end_utc`.
- Final test: kickoff on/after the validation boundary.

All three windows must contain data. Boundaries must be timezone-aware and
strictly increasing. The helper does not tune models or automatically prevent a
caller from repeatedly inspecting the test set; operational discipline remains
necessary.

## Walk-forward model adapters

`make_model_predictor` connects the expected-goals estimator to the walk-forward
runner for three comparable configurations:

- `poisson`: independent-Poisson reference (Dixon-Coles rho=0).
- `dixon_coles`: low-score adjusted model with caller-supplied fixed rho.
- `hybrid`: complete-distribution Poisson/Dixon-Coles blend with caller-supplied
  fixed rho and blend weight.

Every fixture is refit from eligible prior history. The runner also requires
that a historical record's retrieval timestamp precede the target kickoff.

## Tuning and final test discipline

Tune rho and hybrid weight only on the validation window, using the same fixtures
and proper scoring rules for all candidates. Freeze the chosen parameters before
generating final-test forecasts. Do not change the model after observing final
test metrics. Timestamped odds are required before a market-implied benchmark
can be included.

The Poisson, Dixon-Coles and hybrid components are statistical baselines. No
predictive edge, calibration quality, or profitability is established by adding
this evaluation code.
