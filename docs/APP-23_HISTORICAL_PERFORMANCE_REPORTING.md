# APP-23 — Historical performance reporting safeguards

## Reporting scope
- Builds descriptive historical summaries from supplied forecast snapshots and settlement evidence; every row is re-reconciled through APP-22 before inclusion.
- Groups by forecast model name/version and market key to avoid pooling different model versions or market definitions.
- Duplicate settlement IDs are excluded and counted. Invalid, unresolved and non-settled evidence is excluded.
- Reports eligible and excluded counts, group sample sizes, forecast time coverage, and metrics only when the configured minimum sample is met.
- The default minimum is 30 observations per model-version/market group. This is a conservative reporting gate, not a claim that 30 observations prove statistical reliability; callers may configure it explicitly.

## Interpretation safeguards
- Below-threshold groups expose no aggregate metrics.
- Calibration bins remain disabled; no calibration or reliability claim is made.
- Forecast-time versus fixture-kickoff ordering is not represented by the current input contract. Reports explicitly mark pre-match integrity as not assessed and prohibit pre-match performance claims.
- Model versions and market keys remain separate groups. The report does not compare or rank models as better based on these descriptive aggregates.
- Brier score, log loss and selected-outcome accuracy retain APP-22 definitions, including explicit infinite-loss event counts.

## Limits
The module does not retrieve historical results, authenticate source records, verify kickoff times, infer missing data, or claim production accuracy. It is a deterministic reporting layer for supplied evidence only.
