# Result-ledger-backed expected-goals fitting

Use 'omegaplus_engine.models.available_training.fit_available_expected_goals_model'
to fit the existing expected-goals baseline from canonical v2 fixtures and
immutable result revisions. It returns an AvailableExpectedGoalsFit containing
the fitted model and the exact ledger-backed training history with exclusion
counters.

The adapter uses the same fit cutoff as the estimator. Fixtures at or after
the cutoff are excluded. A fixture is trainable only when its latest provider
revision observed by the cutoff is final. Goals come from that revision;
canonical score columns are never used as fallback labels.

Persist the cutoff, input count, date-only exclusions, future-fixture
exclusions, missing/provisional results and void results with every model
artifact.

This integration only guarantees the intended data path. It does not prove
provider completeness, licensing, calibration or predictive skill. Walk-forward
validation remains a separate approval gate.
