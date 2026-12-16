# MODEL-23 — Feature drift monitoring

Compares fingerprinted aggregate histograms from a reference period and a later,
non-overlapping monitoring period. Population Stability Index (PSI) is calculated
using identical caller-defined bin edges. Feature missingness-rate changes are
also measured. Reports are fingerprinted and recorded in an append-only SQLite
ledger.

## Safety and limitations

- Research-only. No retraining, model fitting, champion selection, forecasting,
  or deployment is triggered.
- PSI detects binned covariate shift; it does not establish worse predictive
  performance or concept drift.
- Histogram provenance, bin coverage, source lineage, and point-in-time validity
  are caller-attested, not independently verified by this module.
- Thresholds require calibration on authorized, representative historical
  samples. No real-world calibration or predictive benefit is claimed.
- Operational use requires backtesting false alarms and missed shifts against
  subsequently settled, time-aligned forecast performance.
