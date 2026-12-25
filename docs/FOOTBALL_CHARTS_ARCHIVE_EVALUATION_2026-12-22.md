# Football Charts historical archive evaluation — 2026-12-22

## Source identity and licence

- Dataset: *Football Match Results and Goal Timing, 92 Leagues (2023–2026)*, version 2026.10.
- Author: Damir Devetak / Football Charts.
- DOI: https://doi.org/10.5281/zenodo.23348754
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0).
- Required attribution: Devetak, D. (2026), *Football Match Results and Goal Timing, 92 Leagues*. Data by football-charts.com.
- Pinned CSV: `https://zenodo.org/records/23348754/files/football_charts_matches.csv?download=1`.
- Source release describes 76,991 matches, 92 leagues and 42 countries, covering February 2023–July 2026. The pinned file passed its published MD5 and row-count checks in workflow run 51015193606.

## Actual schema and coverage

The CSV contains 17 fields: league, league_name, country, season, match_date, time, kickoff_utc, home_team, away_team, ht_result, ft_result, home_goals, away_goals, total_goals, result, first_goal_time and all_goal_times.

- Observed rows: 76,991.
- Competitions: 92.
- Countries: 42.
- Dataset date span observed in the downloaded file: 2023-02-17 through 2026-07-05.
- Timezone-aware kickoff_utc values: 76,986; missing: 5.
- Duplicate fixture keys: 2; duplicate rows after first: 2; one key has conflicting full-time scores. These remain quarantined under the existing archive audit.
- Country-level Africa coverage in this CSV is limited to:
  - Algeria — Ligue 1, 720 rows.
  - Egypt — Premier League, 781 rows.
  - Morocco — Botola Pro, 728 rows.
  - Total African rows: 2,229.
- Nigeria/NPFL, South Africa, Ghana and Tunisia are not present in this release. This dataset therefore cannot fill the NPFL coverage gap.

## What this source can and cannot solve

**Can support, subject to the stated CC BY 4.0 attribution:**
- Historical full-time and half-time score labels.
- Goal-minute and total-goal descriptive analysis.
- UTC kickoff chronology for the 76,986 records with valid kickoff values.
- Research baselines and retrospective descriptive profiles, with duplicate/conflict quarantine retained.

**Cannot by itself support strict point-in-time model training:**
- There is no per-match timestamp for the first public availability of the result.
- A current CSV download timestamp is not the result's original publication timestamp.
- Kickoff_utc establishes fixture chronology, not when a score became observable.
- The dataset does not include NPFL and has limited African league coverage.
- It does not contain bookmaker odds in this open release.

Consequently, do not treat these records as strictly training-eligible simply because the licence is permissive and kickoff_utc exists. Keep strict training eligibility at zero unless independent result-availability evidence and the rest of the feature-lineage requirements are satisfied.

## NPFL archival-evidence pilot result

Workflow run 51015090055 completed both the existing international pilot and the new two-match NPFL pilot.

- NPFL fixtures tested: Barau FC 1–1 Katsina United FC; Rivers United FC 1–0 Enyimba FC (20 December 2026).
- Wayback CDX captures returned: zero for both NPFL pages.
- Verified archive captures containing team names and expected score: zero.
- Interpretation: no positive archival candidate was found in this bounded run. This is not proof that the scores were not published or that no other archive/source has evidence.
- The international sample did find three positive archive candidates, all requiring human review. Capture timestamps are only upper bounds.

The NPFL pages remain public references only. Their published rights notice is not an open-data licence; no bulk collection, retention, redistribution or model-training permission has been obtained. No automated NPFL ingestion is authorized.

## Decision

**Retain Football Charts 2026.10 as a rights-cleared historical results/kickoff research source with attribution. Do not represent it as a point-in-time training source or as an NPFL solution.**

Next steps:
1. Keep the archive's published checksum, source version, DOI and attribution pinned.
2. Retain duplicate/conflict quarantine and strict kickoff validation.
3. Continue independent result-availability evidence acquisition and manual review.
4. Seek a separate NPFL data agreement or a genuinely reusable, licensed NPFL source.
5. Do not loosen the strict eligibility gate.


## Live Football Charts coverage cross-check

A separate live `list_leagues` call on 22 December 2026 returned 99 entries (98 leagues plus the UEFA Champions League cup). Filtering by African country returned exactly three current league entries: Algeria Ligue 1 (`algir1`), Egypt Premier League (`egypt`) and Morocco Botola Pro (`morocco`). No Nigeria/NPFL, South Africa, Ghana or Tunisia entry was returned.

The live API tools are documented as 50 calls/day without a key; a free key raises the limit but is explicitly for personal use. Public apps, bots and channels require the provider's Commercial plan. The project has not registered a key or integrated the API. This source's open Zenodo CSV is separately licensed CC BY 4.0; do not conflate that open-file licence with the live API's access terms.
