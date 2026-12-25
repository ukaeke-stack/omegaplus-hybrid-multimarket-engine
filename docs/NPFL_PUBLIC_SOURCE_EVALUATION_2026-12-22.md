# NPFL public-source evaluation — 2026-12-22

## Candidate

- Publisher: Nigeria Premier Football League (NPFL), the official competition organizer.
- Official fixtures/results index: https://npfl.com.ng/fixtures-results/
- Current season: 2026/27.
- Public detail pages expose competition, season, date, local kickoff time, venue, teams and final score.
- Example detail records:
  - Barau FC 1–1 Katsina United FC, 20 December 2026, 4:00 pm, Sani Abacha Stadium, Kano State: https://npfl.com.ng/event/barau-fc-vs-katsina-united-fc-2/
  - Rivers United FC 1–0 Enyimba FC, 20 December 2026, 4:00 pm, Adokiye Amiesimaka Stadium: https://npfl.com.ng/event/rivers-united-fc-vs-enyimba-fc-4/

## What is verified

- The official fixtures/results index links to individual match pages.
- Individual pages expose the match date, 4:00 pm local time, season, venue and final score.
- The detail pages identify the venue in Nigeria. The pilot normalizes the displayed local time using IANA zone `Africa/Lagos` (UTC+01:00, no daylight-saving transition) and records the converted UTC kickoff in the pilot manifest.
- This is a *source-page discovery and archive-evidence pilot*, not an approved historical-data ingestion source.

## Rights and use boundary

- The website footer states © Nigeria Premier Football League and “All Rights Reserved”.
- NPFL's published 2023/24 Framework and Rules identify NPL Ltd/Gte as owner of promotional, marketing, merchandising and advertising rights in the NPFL and its activities. That clause is not a complete database licence analysis, but it reinforces that public accessibility must not be mistaken for an open-data licence.
- No general licence granting bulk extraction, long-term retention, redistribution or model-training use was found in this review.
- Therefore the NPFL pages are currently approved only as manually reviewable public references and a tightly bounded archival-evidence feasibility pilot. Do not bulk crawl, import match-result datasets, train on NPFL data, or redistribute extracted records until written permission / applicable terms have been reviewed and recorded through the provider-authorization gate.
- No NPFL data authorization record has been created. The absence is intentional; the existing ingestion gate must deny collection and training without human-reviewed rights evidence.

## Point-in-time evidence limitations

- Current match pages show final scores but do not expose a trustworthy first-publication timestamp.
- A Wayback capture containing the result can establish only that the score was observable no later than that capture. It is not the exact first publication time.
- No capture result is presumed. The CI artifact will report whether CDX returns snapshots and whether their archived bodies visibly contain both teams and the score.
- The match-page date/time is a scheduled/local kickoff display, not independently verified actual kickoff. The normalized time is used only as a conservative search lower bound for the archive query, pending corroboration from an independent fixture source.

## Pilot scope

Two completed Matchday 18 fixtures from 20 December 2026 are in `data/availability_evidence/npfl_wayback_pilot_manifest.csv`. The pilot is intentionally small. It measures archive evidence yield without ingesting a season-wide dataset.

## Decision

**Status: public reference candidate; data licence unresolved; model-training authorization absent.**

Next steps:
1. Request written permission from NPFL / NPL Ltd/Gte for historical fixture/results collection, retention, internal model training, derived features, and any future commercial product use.
2. Obtain confirmation of any official data API or structured export and its update/publication timestamp semantics.
3. If permission is granted, record the exact agreement, scope, reviewer and effective dates in a provider authorization record before any automated collection.
4. Expand the archival evidence pilot only if the bounded pilot demonstrates useful capture coverage and the access method is permitted.
