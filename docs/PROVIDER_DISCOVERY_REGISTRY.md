# Provider discovery and evidence registry

Checked: 2026-12-18. This is a shortlist of publicly documented commercial football-data candidates, not a statement that any provider has been approved or integrated.

## Current candidate assessment

| Candidate | Publicly documented evidence | Unresolved for OMEGAPLUS |
|---|---|---|
| API-Football | Its published catalogue lists Nigeria NPFL, Federation Cup and CAF competitions. Pricing advertises 100 requests/day free; free seasons are limited. | Per-season NPFL field depth, archive depth, response stability, rate limits at scale, retention and model-training rights. |
| Sportmonks | Advertises 2,200+ leagues/cups; free plan lists Danish Superliga and Scottish Premiership. | Exact NPFL and African season coverage, historical depth, plan costs and rights. |
| Goalserve | Advertises 1,000+ competitions, results back to 2006 and detailed player/team stats from 2016. | NPFL coverage by season, endpoint-level data depth, price and data-use rights. |
| TheStatsAPI | Advertises 150 default competitions, expansion on request, season history and competition-specific odds/xG flags. | NPFL availability, season-level records, price, contract and rights. |
| Entity Sport | Advertises 100+ leagues/countries, REST/JSON and WebSocket; paid plans include current/previous season data, Enterprise multi-year archive. | NPFL coverage, African data depth, historical archive price and rights. |

## Evidence links

- API-Football coverage: https://www.api-football.com/coverage
- API-Football pricing: https://www.api-football.com/pricing
- Sportmonks Football API: https://www.sportmonks.com/football-api/
- Goalserve coverage: https://www.goalserve.com/en/sport-data-feeds/football-api/coverage
- TheStatsAPI coverage: https://www.thestatsapi.com/coverage
- Entity Sport Football API: https://www.entitysport.com/football-api/

The candidate JSON records the public claims and evidence URLs as discovery leads. It does not copy provider data or imply that an endpoint, licence, API key, or provider relationship exists. Public marketing claims are not independently verified service-level guarantees.

## Mandatory approval gates

Before a provider may be enabled, verify all of the following with provider documentation, account entitlements and/or written contractual confirmation:

1. Competition-by-competition and season-by-season coverage, especially NPFL and priority African leagues.
2. Actual historical result depth and completeness (not only a headline league count).
3. API documentation, identifiers, pagination, timezone semantics, correction behavior and status codes.
4. Pricing, quotas, burst limits, service availability and support escalation.
5. Acquisition permission and permitted purposes.
6. Raw-response retention, derived data retention and deletion obligations.
7. Explicit model-training rights.
8. Explicit commercial display/redistribution rights.
9. Security review, credential handling, endpoint allowlisting and operational failure tests.

Acquisition, research, model training and commercial use remain separate permissions. A provider cannot become enabled merely by appearing in this catalogue. The registry is fail-closed by default.
