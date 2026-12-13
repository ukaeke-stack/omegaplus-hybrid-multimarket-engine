# Temporal Leakage Auditor

This tool checks explicit historical prediction cutoffs against canonical fixture kickoffs, result-availability evidence and normalized bookmaker quote timestamps.

## Inputs

- Canonical match v2 CSV.
- Prediction cutoff CSV with the exact header `prediction_id,match_id,prediction_cutoff_utc`.
- Versioned result-availability ledger CSV.
- Normalized market-odds CSV using the `market_odds.py` schema.

## Run

```bash
omegaplus-audit-temporal-leakage \
  --matches data/canonical_matches_v2.csv \
  --predictions data/prediction_cutoffs.csv \
  --availability data/result-availability.csv \
  --odds data/normalized-market-quotes.csv \
  --output reports/temporal-leakage.json
```

## Diagnostics

Flags predictions whose fixture result version was already visible by the declared cutoff; predictions made at or after kickoff; quote observations timestamped after the prediction cutoff; quotes timestamped at or after kickoff; and quote observations retrieved after the prediction cutoff.

The quote retrieval-time flag is deliberately separate from quote-time eligibility. A later retrieval does not automatically invalidate a historical quote if its original timestamp is independently evidenced. Conversely, a provider timestamp is not authenticated merely because it parses.

## Limitations

This is a timestamp consistency audit, not a complete leakage proof. It cannot authenticate provider clocks or archives, inspect feature engineering for target leakage, or prove source publication history. Missing kickoff timestamps cannot be checked for pre-match status. A clean report is not training-readiness certification.
