# Historical source reliability and drift monitoring

TRAINING-10 adds a read-only monitor over successive TRAINING-09 source
reliability evaluation reports.

## Contract

Call `monitor_training_source_reliability_history(evaluation_history,
policy=...)`. Supply at least two prior periods plus the latest period when
using the default minimum of two historical periods. Every report must use
the TRAINING-09 schema, have a unique report fingerprint, a timezone-aware
`as_of_utc`, and per-source paired sample count, agreement rate and reference
coverage rate.

Reports must be supplied in strictly increasing timestamp order. The monitor
does not infer missing periods or silently reorder history.

## Baseline and alerts

For each source, the baseline is the unweighted mean of qualified prior
periods. A historical period qualifies only when its paired sample count meets
the caller's minimum and its agreement rate is available.

The latest period is compared with that baseline. Caller policy controls:
- minimum number of qualified historical periods;
- minimum paired samples per period;
- maximum agreement-rate deterioration;
- maximum coverage-rate deterioration;
- minimum latest agreement rate;
- minimum latest coverage rate.

Missing latest reports, insufficient samples, low latest rates and excessive
deterioration produce explicit alerts. No universal thresholds are embedded.

## Persistence and interpretation boundary

This module does not store or append records. The application or data pipeline
must retain the evaluation history and provide an append-only series. The
monitor reports the supplied fingerprints so downstream storage can preserve
lineage; it does not authenticate those reports or enforce storage immutability.

Alerts are operational signals, not statistical significance tests or proof
of provider misconduct. Competition mix, sample selection, reference quality
and collection-method changes can cause apparent drift. The baseline is
unweighted, and agreement is conditional on paired records; coverage is
reported separately.

The monitor supports only finalized Over 2.5 result-reporting evaluation
reports. It does not measure pre-match prediction accuracy, train/evaluate a
model, generate forecasts or authorize production use.
