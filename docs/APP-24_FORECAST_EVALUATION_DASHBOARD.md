# APP-24 — Forecast evaluation dashboard

## Scope
A read-only dashboard over records already present in the APP-23 evaluation repository. It filters by market, model/version and text search, then reports record count, most-likely-outcome accuracy, mean multiclass Brier score and mean log loss.

## Integrity rules
- The dashboard never creates evaluations, fetches match results, or calls a forecast provider.
- Empty or filtered-empty history shows unavailable metrics, not zero accuracy.
- Every aggregate is scoped to the displayed verified evaluation records; sample size is explicit.
- Corrupt storage is surfaced and is never silently cleared.
- No ROI, settlement, live performance, calibration or model-ranking claim is made.
- Storage remains browser-session-only; no account or server persistence is introduced.

## Verification
Run `node --test tests/app-prototype/forecast-evaluation-view.test.js` and the full app prototype CI workflow.
