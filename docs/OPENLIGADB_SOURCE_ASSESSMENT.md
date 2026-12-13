# OpenLigaDB source assessment and adapter

## Decision

OpenLigaDB is registered as a **disabled, optional historical-results source**.
The adapter is implemented, but the source is not enabled and no dataset has
been imported. It is a useful candidate for testing historical ingestion and
for selected league-season coverage, not a sufficient sole source for the
OMEGAPLUS engine.

## What the source provides

The official API exposes complete league-season match queries at
`/getmatchdata/{leagueShortcut}/{leagueSeason}`. Its Match schema includes a
stable provider match ID, UTC kickoff, competition, teams, a finished flag and
typed result records. The adapter uses only explicit `After90Minutes` result
entries for the canonical full-time goals; it does not substitute extra-time
or penalty scores.

The adapter archives the API payload in a local JSON cache with the exact
request URL and retrieval timestamp. Existing cache files are reused rather
than silently refreshed. The pipeline can then hash that exact cached input
and write a normalized match snapshot and quality reports.

## Licensing and operating constraints

OpenLigaDB states that its data is licensed under ODbL 1.0. Commercial use is
permitted with attribution. If a modified database is publicly redistributed,
the database must remain under ODbL and recipients must not be technically
prevented from exercising those rights. This requires a product-level data
distribution decision before publishing or selling a derived database.

The API terms ask clients to cache responses, poll cheaply with
`getlastchangedate`, limit live-match polling, use backoff on 429/5xx, and
identify the application with a meaningful User-Agent. The season adapter
makes one season request and caches it; it does not implement live polling.

## Critical model-validation limitation

OpenLigaDB is community-entered, with no editorial review or warranty of
accuracy, completeness or timeliness. Its documentation explicitly says it
does not expose a public change history or immutable historical states.

Therefore:
- the adapter's retrieval timestamp records when OMEGAPLUS downloaded the
  response; it is not the time the result first became publicly available;
- the API's `lastUpdateDateTime` is a mutable last-update field, not proof of
  the original public publication time;
- the source cannot independently supply the versioned historical evidence
  required by strict availability-aware walk-forward evaluation;
- a present-day season response must not be backdated and used as if its
  current scores and corrections were known at each historical kickoff.

Use this source only for ingestion engineering, coverage assessment and
carefully labelled retrospective baselines unless independent timestamped
archives are acquired. Do not attach synthetic availability-ledger entries.

## Import

The source is listed in `config/data-sources.json` with `enabled: false`.
After an operator reviews coverage and ODbL implications, enable it explicitly
and run:

```bash
omegaplus-import-openligadb \
  --league-shortcut bl1 \
  --season 2025 \
  --registry config/data-sources.json \
  --cache artifacts/raw/openligadb-bl1-2025.json \
  --output artifacts/openligadb/bl1-2025
```

The example identifies the 2025 season for the Bundesliga 2025/26. Use the
provider's actual shortcut and season value for each target competition.
Coverage must be checked per league and season before selecting training
cohorts.

## Official references

- API specification: https://api.openligadb.de/index.html
- API terms: https://www.openligadb.de/en/terms-of-use
- Data licence: https://www.openligadb.de/en/license


## Why this is not the only source candidate

Football-Data.co.uk has much deeper historical results and bookmaker-odds coverage across many European leagues. However, its official data page says the free dataset is intended for private individuals and not commercial or data-training products using automated bots, scrapers or AI. OMEGAPLUS is being engineered as a standalone product, so that free dataset is not treated as an approved training source without separate written permission or a suitable commercial licence.

OpenLigaDB's ODbL explicitly permits commercial use, subject to attribution and share-alike when redistributing a modified database. That makes it more compatible with commercial experimentation, but its community-entered coverage and lack of immutable snapshots make it unsuitable as the sole evidence source for strict historical validation.

The source strategy should therefore be multi-provider:
- use OpenLigaDB only for compatible league-season ingestion and clearly labelled retrospective baselines;
- obtain a separately licensed commercial feed for broad, reliable results and odds coverage;
- acquire independent archived observations or source publication records for strict availability-aware evaluation;
- keep each provider's licence, coverage, quality and historical-version limitations separate in the registry and reports.
