# OMEGAPLUS Workstream Roadmap and Historical Dataset Research

**Status date:** 2026-12-15  
**Purpose:** Organise the standalone OMEGAPLUS Hybrid Multimarket Engine into accountable workstreams and select a lawful, sufficiently broad historical data foundation before production model training.

## Product direction — owner decision

The owner confirms that OMEGAPLUS is intended to become a paid-access football prediction platform for other users, provided the engine works as intended and demonstrates the required capability. This is a future product objective, not a claim that predictive performance or production readiness has already been achieved.

**Engineering and data-policy consequence:** treat commercial deployment as the target architecture from the start. Prefer data sources whose written terms permit the intended commercial model training, storage/retention and delivery of derived predictions. Do not rely on personal-use or academic-only licences. Keep provider provenance, licence/attribution metadata, data lineage, model and dataset versioning, access controls, security, auditability and operational monitoring as first-class requirements. A private pilot may be used during development, but it does not waive source licence restrictions or establish commercial rights.

## Operating rules

- Workstreams are programme-level areas; implementation remains small, reviewable, tested increments and dependency-aware pull requests.
- No synthetic or illustrative records may enter historical datasets, training, backtests, or performance claims.
- No source is enabled for import until its licence, permitted use, attribution, redistribution, version, checksum, provenance and coverage have been reviewed, including explicit compatibility with the intended future commercial product.
- Preserve raw provider files unchanged. Store normalized copies separately with SHA-256 fingerprints and row-level source metadata.
- Preserve date-only values as dates. Never invent kickoff times or result-publication timestamps.
- Chronological evaluation only; maintain an untouched final test period and prevent post-kickoff information leakage.
- A passing unit test does not prove source truth, dataset completeness, predictive value, or commercial permission.

## Ten workstreams

| ID | Workstream | Scope / deliverables | Current position | Exit criteria |
|---|---|---|---|---|
| WS-01 | Data acquisition and source governance | Provider register, licence review, source adapters, immutable raw releases, access and cost decisions | Adapter and source-governance proposals exist; WFD and odds sources remain disabled; no verified historical import | Written rights compatible with commercial model training and intended product use; reproducible release retrieval; immutable raw files and checksums |
| WS-02 | Data validation and identity resolution | Canonical match/competition/team IDs, aliases, fixture reconciliation, result-version provenance, conflict review | Canonical schema v2, crosswalk/reconciliation and result-availability work exist in draft PRs | Independently reviewed identities; unresolved conflicts excluded; provenance complete |
| WS-03 | Dataset preparation and coverage | Competition-season inventory, monthly coverage, missingness, duplicate and quality reports, leakage-safe training cohort | Coverage audit/CLI and monthly audit proposals exist; no independently reviewed expected inventory or imported corpus | Audited coverage by competition/season/month and target field; training eligibility computed from licence and time rules |
| WS-04 | Baseline and specialist model development | Reproducible baselines, market-specific target/settlement definitions, specialist estimators | Baseline and research model code exists; real-data fitting is not established | Models fitted on approved historical data with immutable dataset/model fingerprints |
| WS-05 | Hybrid model and routing | Specialist registration, ensemble/stacking, fallback/abstention policy, versioned inference | Routing and market contracts exist; full hybrid model has not been validated on real data | Out-of-fold ensemble design, leakage-safe fitting, specialist coverage and stable inference contract |
| WS-06 | Evaluation, calibration and robustness | Walk-forward backtests, temporal holdouts, calibration, uncertainty, competition/season stress tests | Evaluation and availability-aware foundations exist; no verified historical performance evidence | Reproducible evaluation on approved data; untouched holdout; calibration and uncertainty report |
| WS-07 | Forecast service and API | Live fixture/result provider adapters, forecast execution, API, auth, idempotency, persistence | API contracts and lifecycle components are proposed; live fixture provider and forecast service remain integration blockers | Authenticated service with real provider data, operational monitoring and contract tests |
| WS-08 | Application and user experience | Web/mobile client, fixtures, prediction centre, history, dashboards | Mobile-first prototype and APP-20–26 increments are open/draft; no production forecast submission | Client integrated with authenticated service; no illustrative data presented as live |
| WS-09 | Production integration and release | Deployment, secrets, database, backups, security, observability, release controls | Not production-ready; dependencies above remain open | Reproducible deployment, security review, rollback, backups and operational acceptance |
| WS-10 | Monitoring and model governance | Prospective prediction ledger, settled outcomes, drift, model review, promotion/revocation controls | Research approval, append-only and evaluation components exist in draft branches | Prospective evidence and governed human release decisions; monitored model lifecycle |

### Workstream execution policy

1. WS-01 to WS-03 are the immediate critical path. Data acquisition, rights, identity and coverage must be resolved before fitting production candidates.
2. WS-04 to WS-06 may continue using explicitly labelled test fixtures and existing code contracts, but no performance claim or production model approval is permitted without the approved real dataset.
3. WS-07 to WS-09 may progress in parallel where interfaces are stable, but the app must continue to label forecast generation unavailable until a real forecast service is connected.
4. WS-10 governance can be built in parallel; it cannot substitute for prospective evidence.
5. Each increment must name its workstream, dependency, files changed, tests run, CI state, data boundary and remaining blockers.
6. Commercial launch is gated on documented data rights, independent out-of-sample evidence, prospective performance tracking, calibrated uncertainty, security/privacy review, reliable forecast delivery and an operational support/incident process. A technically working app alone is not sufficient.

## Historical dataset research: initial findings

### Candidate A — World Football Database (WFD), openly licensed subset

- Published release: v1.0.0, 114,654 completed results across 57 competitions, 1888-89 through 2025-26.
- Declared compilation licence: CC BY 4.0; source rows are restricted to documented CC0 upstream sources and retain upstream source/licence metadata.
- Fields include competition, country, season, date, teams, full-time score, some half-time/penalty fields, source and source licence.
- Release includes checksums and a build summary.
- Important gaps: competition coverage is uneven; major modern league coverage is not comprehensive; no odds, lineups, player statistics, goal times or immutable result-publication history; some records have no date or half-time score.
- The source date is often date-only. It cannot be converted into a fabricated kickoff timestamp or used as proof of when a result became available.
- Initial assessment: **best low-cost, low-rights-friction starter corpus for result-only pipeline validation**, not a sufficient standalone production training corpus for a global multimarket engine.

### Candidate B — OpenFootball world and competition repositories

- Public-domain CC0 data includes African competitions such as Nigeria's top division, Egypt, Morocco and Algeria, alongside Asia and other regions.
- Useful as a targeted African coverage supplement and for fixture/result cross-checking.
- Coverage varies by competition and season. It is not a complete historical global database, and availability/public-domain status does not guarantee every season is complete.
- Initial assessment: **strong African supplement**, subject to per-repository and per-season audit.

### Candidate C — Large ODC-BY historical results collection

- Public repository reports approximately 1,237,935 results across 207 top-tier domestic leagues and 20 international tournaments, 1888–2023.
- Licence is Open Data Commons Attribution (ODC-BY), which requires attribution and review of database-related obligations.
- Maintainer explicitly warns that older results contain errors and that historical team mergers/splits may not be consistently resolved.
- Initial assessment: **potential breadth source, not accepted yet**. Review exact licence, upstream lineage, row-level source evidence, team identity quality, and whether its obligations fit our intended commercial use before any import.

### Candidate D — Sportradar Soccer API

- Official documentation says historical data can extend to 2007 depending on competition and coverage tier; current season plus two previous seasons is the general rule.
- Season and competition coverage must be checked individually using its coverage matrix and season-info endpoints. Some historical statistics may be absent.
- Paid commercial provider candidate; historical access, commercial rights, retention and redistribution terms/pricing need a provider quote and written confirmation.
- Initial assessment: **strong candidate for deeper statistics and structured historical coverage**, subject to coverage and commercial terms.

### Candidate E — Sportmonks Football API

- Provider materials advertise coverage of more than 2,300 leagues, with a separate prediction API covering more than 1,350 leagues.
- Marketing-level league counts do not establish the depth of historical seasons, match-stat fields, odds archive, African competition completeness or rights to retain/reuse data for model training.
- Initial assessment: **commercial candidate to benchmark against Sportradar**, pending season-level coverage export, field availability, pricing and written data-use terms.

### Excluded or restricted source

- Football-Data.co.uk explicitly limits its free CSV/Excel files to private personal betting and/or academic research; it states the data is not intended for commercial or AI data-training projects without permission. Do not use it for this project absent an appropriate commercial licence. The site directs non-personal use toward a paid provider.
- Do not treat free download access as a licence.

## Initial recommendation

Use WFD v1.0.0 plus OpenFootball African repositories as the **initial open-data pilot**, not as the final complete training dataset. In parallel, request season-level coverage and written commercial terms from Sportradar and Sportmonks. Evaluate the large ODC-BY corpus only after legal and provenance review.

Do not pay for a provider until we have a written coverage matrix for the competitions/seasons/fields we actually need and confirmation of model-training, storage, retention, derived-output and redistribution rights.

## Required target dataset specification

The final corpus must be designed by target market rather than match-count alone.

**Core match layer**
- Stable provider and canonical fixture IDs; competition, country, season, stage/round; canonical home/away teams and aliases.
- Scheduled kickoff with original timezone and normalized UTC; explicit timestamp precision and source.
- Match status and final score, including extra-time/penalty treatment separated from regulation-time score.
- Source row/reference, provider, retrieval timestamp, release/version, raw-file SHA-256, row-level licence and attribution.
- Corrections/revisions and result-availability timestamps where independently evidenced.

**Market-specific layers**
- Historical bookmaker odds with bookmaker, market, selection, line, decimal price, quote timestamp, source event ID and event-to-fixture crosswalk.
- Team/match statistics (shots, shots on target, corners, cards, fouls, possession, etc.) with definitions and observation time.
- Lineups, substitutions, injuries/absences and player features only where licensed and time-stamped as available before kickoff.
- Do not infer missing fields from final results or retrospective summaries.

**Coverage dimensions**
- Competition x season x month x field/market, not only total rows.
- Men’s senior top divisions and major cups first, with explicit Africa/CAF and Nigeria NPFL coverage targets.
- Separate counts for expected fixtures, observed fixtures, final outcomes, timestamped odds, statistics and unresolved identities.
- Minimum coverage thresholds to be set after the target league inventory and provider coverage exports are available; never manufacture a target count.

## Decisions and next actions

1. **Product direction confirmed:** future paid-access platform for other users, conditional on the engine proving it works as intended and is sufficiently capable. Commercial use is therefore the governing target for data-rights and architecture decisions.
2. Define and approve the initial priority competition inventory. Proposed starting scope: leading European first divisions and major UEFA competitions, leading African first divisions/CAF competitions, and Nigeria NPFL; expand after the coverage audit.
3. Review provider-specific written quotes, coverage exports and permitted-use terms before approving any paid data subscription.
4. Keep any private pilot clearly separated from commercial launch approval; private operation does not override dataset licence restrictions.

## Research references

- World Football Database dataset, DOI: https://doi.org/10.5281/zenodo.24420784
- WFD dataset card and schema: https://huggingface.co/datasets/mattcrawford/world-football-match-results
- OpenFootball world (CC0): https://github.com/openfootball/world
- Large ODC-BY football results collection: https://github.com/schochastics/football-data
- Sportradar historical data: https://developer.sportradar.com/soccer/docs/soccer-ig-historical-data
- Sportradar coverage tiers: https://developer.sportradar.com/soccer/docs/soccer-ig-data-coverage-tiers
- Sportmonks API documentation portal: https://postman.sportmonks.com/
- Football-Data fair-use policy: https://football-data.co.uk/contact.php

**Research status:** Desk research only. No dataset has been downloaded, licence approved, provider contracted, or historical records imported by this roadmap change.
