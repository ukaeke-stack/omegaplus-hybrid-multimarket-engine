# APP-22 — Forecast history interface and result recovery

- Adds a read-only Forecast Result History panel, separate from prepared Research Request History.
- Searches fixture, market, model and result/request/job identifiers; filters by market; opens selected result details.
- Reuses APP-20 validated result rendering for probability/confidence distinction, uncertainty, warnings and source provenance.
- Shows empty, filtered-empty, unavailable-repository and corrupt-recovery states.
- Reads only through APP-21. It never inserts results, submits requests, polls jobs or runs inference.
- Browser session storage is prototype-only, not account sync or production persistence. Live forecast submission remains disabled, so a fresh session should show no saved results.
- No match outcomes, settlement or accuracy are inferred. API-1 approval, authenticated backend persistence, fixture provider and forecast service remain blockers.

Run: `node --test tests/app-prototype/*.test.js`.
