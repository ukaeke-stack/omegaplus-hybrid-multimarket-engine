# Football Charts provider reassessment — 2026-12-23

## Decision

**Use as a read-only research and current-season coverage candidate; do not yet make it a production ingestion dependency.**

The connected Football Charts catalogue tool was queried on 2026-12-23. It returned 101 catalogue entries, including a UEFA Champions League cup entry. The returned catalogue contained no Nigeria/NPFL entry. The only African country entries in this catalogue response were Algeria (Ligue 1), Egypt (Premier League) and Morocco (Botola Pro). This independently confirms that the current provider catalogue does not solve NPFL coverage.

The provider's public documentation describes a free no-key tier and a free-key tier, but it also distinguishes personal/research use from commercial access. The free-key terms are described as personal use; commercial use is described separately. A connected read-only assistant tool is not a grant of rights to copy, persist, train on, redistribute or serve provider data from this repository.

## Current capability and limitations

The provider documents:
- Results with full-time and half-time scores and first-goal timing.
- Fixtures and baseline model probabilities.
- Tables, team form, goal-timing summaries and some team-level match statistics.
- A public prediction track record with scored predictions and calibration-oriented summaries.
- No bookmaker odds through the connected tool.
- No player-level data, lineups, injury data or in-play event stream through the connected tool.

The provider describes its baseline probabilities as Dixon–Coles-based and explicitly says its baseline does not beat the bookmaker market. It must therefore be treated as a comparison/reference baseline, not as an independent truth source or a model to promote.

## Licensing and integration gate

The provider's current public documentation states:
- No-key access is limited to current and previous seasons and has a request quota.
- A free key increases the quota but is described for personal use.
- Commercial API access is a separate tier.

No account was registered, no key was requested, no paid tier was activated and no credentials were added to GitHub. Before production ingestion or model training, the project needs written terms that explicitly cover internal model training, data retention, transformation, derived-feature use, and commercial software deployment if intended. Do not infer those rights from API availability, an assistant connector, or the open dataset's separate CC BY 4.0 licence.

## Engineering disposition

| Component/use | Decision | Reason |
|---|---|---|
| Connected catalogue for discovery | Retain for research | Read-only discovery provides current coverage and season metadata. |
| Provider probabilities | Retain as benchmark only | Useful comparison; provider says its baseline does not beat bookmaker market. |
| Production ingestion | Defer | Commercial training, retention and redistribution rights are not established. |
| NPFL coverage | Replace/search alternative | Current catalogue has no Nigeria/NPFL entry. |
| Historical labels archive | Retain Football Charts Zenodo snapshot | Separate CC BY 4.0 archive is useful for kickoff-and-label analysis, but has no per-match result-availability times. |
| Historical feature generation | Blocked pending point-in-time evidence | Current/updated results do not establish what was known before each historical forecast cutoff. |

## Verification references

- Provider API and MCP documentation: https://www.football-charts.com/developers
- Provider plans and access: https://www.football-charts.com/football-api-pricing
- Provider source comparison, measured 2026-12-02: https://www.football-charts.com/free-football-data
- Open historical archive (separate licence and scope): https://doi.org/10.5281/zenodo.23348754

## Training-readiness impact

This reassessment does not change the strict historical training-eligibility count. It remains **zero** until feature-level point-in-time evidence and result-availability evidence pass the project's review gate. Current-season API results may be useful for prospective collection only after the source rights and collector controls are approved.
