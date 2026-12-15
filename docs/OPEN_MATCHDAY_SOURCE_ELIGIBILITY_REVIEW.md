# Open-matchday source eligibility review

**Review date:** 2026-12-15  
**Repository:** https://github.com/oladeeayo/open-matchday  
**Reviewed public references:** README.md, DATA_DICTIONARY.md, DISCLAIMER.md (repository documentation)

## Decision

**Do not integrate Open-matchday into the commercial OMEGAPLUS training, serving, distribution or paid-prediction pipeline.** The repository describes its compilation as informational/non-commercial and explicitly prohibits selling it, sublicensing it, charging for access to it, or presenting it as a commercial data feed. Its disclaimer also states that upstream provider rights remain applicable and are not overridden by the compilation's terms.

Keep the source inventoried as **research-only / permission-required**, disabled by default. Reconsider only after written permission from the relevant rights holders explicitly covers the intended acquisition, retention, transformation, model-training, serving and commercial use. A public GitHub repository, free download, attribution or a permissive-looking citation record is not that permission.

## Publicly documented dataset shape

The repository describes a daily refreshed 2026/27 collection covering 75 competitions, with separate per-competition CSV files:

- `results_<season>.csv`: settled results, optional half-time scores, match statistics and goal-minute text.
- `fixtures_<season>.csv`: scheduled fixtures without scores or statistics.
- `goals_<season>.csv`: goal-event rows for selected competitions.

The documented result schema includes gameweek, date, time, home/away names, full-time score/result, optional half-time score/result, shots, shots on target, fouls, cards, corners, selected corner splits, goal-minute text and a source label. The documentation reports over 8,500 result rows and over 9,100 fixture rows at the time of review. These are upstream self-reported, time-sensitive figures, not independently verified OMEGAPLUS coverage counts.

## Material quality and modelling limitations

1. **Kickoff-time convention:** the documentation describes dates as UTC but times as a fixed CET-1 convention. It warns that summer fixtures can be one hour off local time. Do not convert these values to UTC or Nigeria WAT without a reviewed, date-aware timezone rule and independent validation.
2. **Uneven feature coverage:** the upstream documentation reports half-time scores on roughly 20% of result rows, shots/fouls/cards and corner totals on roughly 19%, and goal minutes on roughly 8%. Blank values mean unavailable, not zero.
3. **Limited predictive inputs:** it explicitly says the dataset does not provide xG, lineups, injuries, odds or play-by-play. It is therefore not a standalone input for the full multi-market forecast engine.
4. **Identity and round quality:** team spellings follow the winning upstream provider and can vary. Gameweeks are derived for some providers rather than official rounds. Team alias resolution and round provenance require separate review.
5. **Freshness:** the repository says it is rebuilt daily, not live, and that some source feeds lag. It must not be used for in-play decisions or assumed to be a verified real-time fixture authority.
6. **Provider lineage:** the compilation merges multiple providers, including football-data.co.uk, ESPN, FotMob, Soccerway, OpenLigaDB and fixturedownload. The repository states that those providers retain their own terms. Each underlying source and field lineage needs separate rights and quality review.

## OMEGAPLUS handling

- Register the source as `open_matchday` with acquisition, training and commercial permissions false.
- Do not add it to the commercial training allowlist or production forecast-serving source set.
- Do not download, mirror, redistribute or persist its full CSV corpus as part of the commercial pipeline under the currently documented terms.
- If a separately authorised research review is undertaken, keep its artefacts segregated from commercial data and retain commit-pinned provenance, file hashes, source labels, null semantics and per-field lineage.
- Do not treat the repository's stated 75-competition list or row counts as verified coverage. A future eligibility review must compare actual per-competition files and seasons against the OMEGAPLUS inventory without assuming all rows are complete or equally reliable.
- A future adapter must remain blocked until legal eligibility and the intended use are explicitly approved. This review does not create an adapter or enable any source.

## References

- Repository and overview: https://github.com/oladeeayo/open-matchday
- Data dictionary: https://github.com/oladeeayo/open-matchday/blob/master/DATA_DICTIONARY.md
- Disclaimer and rights notice: https://github.com/oladeeayo/open-matchday/blob/master/DISCLAIMER.md
- League index: https://github.com/oladeeayo/open-matchday/blob/master/LEAGUE_INDEX.md

**Status:** research review recorded; commercial use blocked; no data acquired; no model trained.
