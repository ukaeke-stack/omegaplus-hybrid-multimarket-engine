# Free Historical Football Dataset Source Inventory

**Status:** desk-researched candidate inventory; no source has been downloaded, imported, or approved for training by this document.  
**Project target:** build OMEGAPLUS toward a future paid-access prediction platform, while spending nothing on data subscriptions for now.

## Decision rule

"Free to download" is not the same as "free for commercial use". Classify every source by its actual licence and upstream provenance. During the no-budget phase, prefer public-domain/CC0 sources and other sources whose licence clearly permits the intended use. Do not put non-commercial-only data into the commercial product's training pipeline unless the rights holder grants written permission. Do not redistribute raw data merely because it is publicly accessible.

## Priority free sources

| Priority | Source | Data available | Licence / use position | OMEGAPLUS use |
|---|---|---|---|---|
| 1 | OpenFootball world | Fixtures and results; African repositories include Nigeria, Egypt, Morocco and Algeria, plus other regions | Repository declares CC0/public domain | First-choice Africa-focused result/fixture source; audit seasons and coverage before import |
| 1 | OpenFootball European and international repositories | Historical fixtures/results for major competitions; companion repositories cover other regions and World Cups | OpenFootball repositories declare public-domain/CC0; verify each repository's own licence | Build a broad result-only foundation; verify competition/season completeness |
| 1 | World Football Database (WFD) v1.0.0 | 114,654 results, 57 competitions, 1888-89 to 2025-26; scores, teams, dates and source metadata | Compilation CC BY 4.0, with upstream source/licence metadata; attribution required | Useful broad result-only corpus, but not a full odds/statistics dataset; audit per-row rights and fields |
| 2 | schochastics/football-data | Repository reports about 1.2m results across 207 top-tier domestic leagues and 20 international tournaments, 1888-2023 | ODC-BY; attribution and database obligations require review | Potentially valuable breadth supplement after provenance, quality and ODC-BY obligations are reviewed |
| 2 | footballcsv | Clean CSV results for selected leagues including England, Spain, Germany, Austria and MLS | Curated index reports CC0; verify the specific repository and source provenance | Convenient normalized results supplement; competition and season coverage limited |
| 2 | international_results | Men's full international match results since 1872, plus some goalscorers and shootouts | Curated index reports CC0; verify repository licence at import | International football supplement |
| 2 | Fjelstul English Football Database | 208,000+ English league matches from 1888-2024, with appearances and standings | CC BY-SA 4.0; share-alike and attribution obligations need review | Useful England-specific research source; isolate pending compatibility review |
| 3 | BrazilianFootball/Data | Brazilian Série A-D and Copa do Brasil match records, 2013-2025 | Repository reports MIT; verify data provenance and any upstream conditions | Potential Brazil supplement, not global coverage |
| Excluded for commercial pipeline absent permission | Football-Data.co.uk free files | Results, stats and historical odds for many European leagues | Site explicitly restricts free data to private/academic use and excludes commercial or AI training without permission | Do not train the intended commercial product on this data unless written permission is obtained |
| Excluded for commercial pipeline absent permission | open-matchday | Current-season fixtures/results and some stats for 75 competitions | Explicitly informational/non-commercial; prohibits selling, sublicensing, charging access or commercial data-feed use | Do not use as commercial training source. Could be considered only for isolated non-commercial research after terms review; do not mix into commercial corpus |
| Research-only / permission review | StatsBomb open data | Selected competitions with event-level data | Provider-specific terms and attribution requirements; not a blanket unrestricted commercial licence | Do not import until terms are reviewed for model training, storage and derived commercial predictions |

## What this means for the no-budget phase

A credible initial build is possible without paid subscriptions, but it will be narrower than the final multimarket ambition:

1. **Results and fixtures first:** assemble CC0/OpenFootball plus WFD (CC BY 4.0) where attribution and upstream rights are verified. Add selected CC0 repositories only after source-level checks.
2. **Africa coverage:** explicitly audit Nigeria NPFL, Egypt, Morocco and Algeria by season. Do not assume repository presence means full season coverage.
3. **European coverage:** prioritize major first divisions and UEFA competitions available in the open repositories. Record missing seasons rather than silently filling them with questionable sources.
4. **International matches:** add a separate men's international results cohort from a verified CC0 source.
5. **Advanced features:** do not assume free results data includes historical pre-match odds, lineups, injuries, shots, xG, player availability or timestamped statistics. These may remain unavailable without new open releases or negotiated permission.
6. **No invented data:** do not synthesize missing odds, kickoff times, stats or result-publication timestamps. Keep date-only records at date precision.
7. **Commercial gate:** before a paid launch, re-check each dataset's licence/version and obtain legal review where needed. A commercial platform may publish derived predictions only if the relevant source terms permit that use; no blanket conclusion is made here.

## Required ingestion controls

- Record dataset name, repository URL, exact release/commit, retrieval date, licence identifier and licence text hash.
- Preserve raw archive/files unchanged and calculate SHA-256 checksums.
- Retain source-level and row-level provenance where available.
- Keep licence eligibility separate from technical data-quality eligibility.
- Normalize competition, team and fixture IDs through reviewed crosswalks; quarantine ambiguous joins.
- Report coverage by competition x season x month x field, with expected/observed counts and missingness.
- Keep date precision and source timestamps; never infer pre-match availability from a final result page.
- Keep training, validation and test periods chronological. Exclude any field not proven available before kickoff from pre-match features.
- Keep restricted/non-commercial research data in a separate quarantined area; do not merge it into the commercial training cohort.

## Recommended implementation order

1. Build a source register and licence gate for OpenFootball and WFD.
2. Download only the selected public releases; preserve immutable raw files and checksums.
3. Build a coverage audit for NPFL, Egypt, Morocco, Algeria, leading European first divisions and major UEFA competitions.
4. Add reviewed CC0 supplements (footballcsv and international_results) if they fill documented gaps.
5. Evaluate the ODC-BY corpus and CC BY-SA sources separately; do not make them default inputs until obligations are reviewed.
6. Publish a dataset readiness report before any real-data model fitting.

## References

- OpenFootball world (CC0): https://github.com/openfootball/world
- OpenFootball project: https://github.com/openfootball
- World Football Database DOI: https://doi.org/10.5281/zenodo.24420784
- WFD dataset card: https://huggingface.co/datasets/mattcrawford/world-football-match-results
- ODC-BY results collection: https://github.com/schochastics/football-data
- Curated open football data index (source and licence map): https://github.com/withqwerty/open-football
- Football-Data.co.uk data and restrictions: https://football-data.co.uk/data.php
- open-matchday data and non-commercial terms: https://github.com/oladeeayo/open-matchday
- StatsBomb open data: https://github.com/statsbomb/open-data

**Current limitation:** this is a source inventory, not an imported dataset or validated training corpus. The repository must not claim that historical data has been acquired until files, checksums, row counts, licence records and coverage audits are committed and reviewed.
