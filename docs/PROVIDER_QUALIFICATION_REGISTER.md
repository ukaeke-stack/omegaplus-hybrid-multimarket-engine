# Provider qualification register

Last connector review: 2026-12-16. This is an engineering capability and account-access review, not a legal opinion. Provider rights must be confirmed from current contracts and terms before any source is enabled.

## Qualification rules

A provider is not production-approved merely because a ChatGPT connector can retrieve data. Before use, OMEGAPLUS must document:

1. Exact datasets, competitions, seasons, fields and geographic coverage.
2. Stable IDs and timestamp semantics, including event kickoff and when each datum became available to the provider.
3. Data accuracy, update cadence, correction policy, outages and historical retention.
4. Explicit rights for collection, storage, derived features, model training, commercial display and redistribution as separate use cases.
5. Rate limits, service-level expectations, credential handling and costs.
6. Reproducible provider contract tests using real responses with secrets removed.

The source registry records an operator's reviewed terms reference and permitted purposes. A source must have an explicit `fixture_ingestion` permission before the fixture pipeline accepts its records. Other purposes (historical training, forecast features, odds ingestion, Match Centre display, research and independent benchmarking) require separate permission. A provider's prediction output is never a production OMEGAPLUS model input.

## Connector review

### StatsConnect / SmrtStats

- Account state observed 2026-12-16: Free plan, 100 requests per period, zero used, no video entitlement.
- The connector's data-source statement describes compiled public football market and transfer data.
- Competition discovery returned an email-verification requirement; the account must be verified before coverage can be inspected.
- The connector directs licensing questions to SmrtStats. The available source statement does not establish rights for persistent storage, historical model training, forecast features, commercial display or redistribution.
- Decision: **not qualified for production ingestion**. Revisit after email verification, competition/season coverage inspection and written rights confirmation for each intended use.

### Football Charts

- Provides historical results, selected league/team statistics, upcoming fixtures and its own statistical-model probabilities in its connected tools.
- Its model output may be retained only as an isolated, labelled independent benchmark if applicable terms permit. It must not enter OMEGAPLUS production features, training labels, forecasts or champion selection.
- Its published calibration aggregates include mixed Over/Under market categories; those aggregates must not be represented as the hit rate of Over selections alone.
- Decision: **benchmark/research candidate only**, subject to terms and reproducible evaluation; not a production forecast source.

### Live Football API

- The connector's stated provider restrictions prohibit use of its data for betting predictions or odds/value assessments.
- This rules it out as an input to the OMEGAPLUS prediction pipeline. Any neutral Match Centre display use also requires a separate terms review.
- Decision: **excluded from prediction and odds pipelines**.

### Odds-API.io

- Connected account check reported no active plan.
- No live odds entitlement or feed access has been verified.
- Decision: **not available for ingestion** until an active plan and data rights are confirmed.

### TheStatsAPI Football

- The connected tool returned `KEY_REVOKED` during the prior connector review.
- No current coverage or access can be relied upon until credentials are repaired and rechecked.
- Decision: **blocked**.

### Firecrawl

- The account check reported available public-web research credits at the time of review.
- Web scraping is useful for discovery and evidence capture but does not, by itself, grant a durable data licence, stable API contract, historical timestamp guarantee or redistribution rights.
- Decision: **research and source-document discovery only** unless a specific source's terms independently authorize a broader use.

## Current decision

No provider is approved by this register for production fixture ingestion, forecast features, model training or odds ingestion. The APP-38 code gate is intentionally provider-neutral. No provider credentials, live fixtures, odds, model predictions or external forecast outputs were added to the repository.
