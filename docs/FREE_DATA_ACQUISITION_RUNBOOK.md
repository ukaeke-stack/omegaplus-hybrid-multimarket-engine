# Free Football Dataset Acquisition Runbook

## Scope

This runbook begins the no-subscription historical-data phase. It deliberately separates obtaining immutable source bytes from parsing, normalization, quality approval and training eligibility.

## Competition coverage priority

The engine is global-first, not Africa-first. Acquisition, historical coverage reports, validation samples and model-evaluation cohorts must follow this order:

1. **Global and international national-team competitions:** FIFA World Cup, continental championships, qualification campaigns and major international tournaments.
2. **Major international club competitions outside Africa:** UEFA Champions League, Europa League and Conference League; CONMEBOL Libertadores and Sudamericana; AFC Champions League Elite and other major cross-border competitions where reliable data is available.
3. **Leading European domestic competitions:** the major first divisions and domestic cups across England, Spain, Germany, Italy, France, Portugal, Netherlands and other established European football markets.
4. **Other major football countries and leagues worldwide:** leading first divisions in South America, North/Central America, Asia and the Middle East, including Brazil, Argentina, Mexico, United States/Canada, Japan, South Korea and Saudi Arabia where source coverage is verified.
5. **Other well-documented first divisions worldwide:** expand by actual historical depth, field completeness and source reliability, not by geography or an arbitrary match-count target.
6. **African competitions:** CAF club and national-team competitions, followed by the best-documented African first divisions.
7. **Nigeria:** NPFL and other Nigerian competitions are included when scheduled and when evidence is available, but Nigeria is one component of global coverage, not the engine's primary dataset focus.

This is a prioritization order, not permission to accept poor data from a higher tier or exclude reliable data from a lower tier. Within each tier, rank sources by licensing clarity, season depth, match completeness, provenance, identity quality and field coverage. Do not pad the dataset with weak competitions to meet a target count. Maintain separate coverage and quality metrics by competition, country, season and source.

## Approved first source set

- `openfootball/world` — CC0, includes African competition directories such as Nigeria, Egypt, Morocco and Algeria.
- `openfootball/england`, `openfootball/europe`, `openfootball/football.json`, `openfootball/worldcup`, `openfootball/worldcup.json`, `openfootball/leagues` — public-domain/CC0 repositories, each to be audited for exact competition and season coverage.

The downloader allowlist is intentionally narrow. Add a repository only after its own licence and source provenance are checked. WFD is handled by the existing checksum-gated WFD adapter and must retain CC BY 4.0 attribution and upstream metadata; its bulk/commercial reuse terms require separate review, so it is not silently included in this CC0 allowlist.

## Reproducible acquisition

The command requires a full immutable Git commit SHA. Branch names such as `main` are rejected. Obtain the commit SHA from the repository's commit history, then run:

```bash
python -m omegaplus_engine.data.free_sources \
  --repository openfootball/world \
  --commit <40-character-commit-sha> \
  --output data/raw/openfootball-world-<commit>.zip
```

The tool:
- downloads from GitHub codeload at that exact commit;
- enforces a maximum archive size;
- refuses to overwrite an existing raw archive;
- stores the raw ZIP unchanged;
- writes a JSON sidecar with repository, commit, declared repository licence, retrieval timestamp, byte count and SHA-256;
- labels the result raw-only and not training-approved.

## Required next stages

1. Inspect the downloaded archive and list competition files without modifying the raw ZIP.
2. Build a parser for the source format with tests against representative files from each target competition.
3. Preserve original date precision; do not manufacture kickoff times from date-only fixtures.
4. Normalize team and competition names only through reviewed crosswalks; quarantine ambiguous identities.
5. Produce coverage by competition, season, month and field, including missing/duplicate/conflict counts.
6. Keep the raw source and normalized output separate; retain source file path and row-level provenance.
7. Approve training eligibility only after licence, provenance, time-availability and quality gates pass.

## Observed batch audit output

The OpenFootball batch importer writes a source-observation audit alongside its JSONL output. It reports observed rows by exact competition label, source file, year-month and kickoff precision; per-competition observed date span, month count and source-file count; explicit season values only when the parsed source row actually contains a separate `season` field; malformed rows, missing fields, invalid scores and duplicate/conflicting fixtures. An absent season field remains unassigned. Competition headings and calendar dates are not split or interpreted to manufacture season labels, and observed date spans do not certify season completeness. Every report remains `training_eligibility: not_approved` until independent licence, provenance, time and quality gates are reviewed.

## No-budget data boundary

These public-domain result repositories provide a starting results/fixtures corpus. They do not automatically supply historical odds, xG, injuries, lineups or all advanced statistics. No synthetic values may be added to fill those gaps. No model-performance claim is justified until real records are imported, audited and evaluated chronologically.


## Source-to-competition coverage and rights registry

The machine-readable source list is `config/data_sources.example.json`. It records OpenFootball World as a candidate public dataset and retains Football-Data.co.uk and Open-matchday as research-only candidates. The WFD candidate remains disabled pending provenance and commercial-use review. No source is enabled by default.

The companion `config/source_competition_coverage.example.json` records each source's coverage evidence state separately from its rights state. All entries currently use `not_assessed`, have no competition IDs or seasons asserted, and therefore do not claim that any competition is covered. The inventory must be updated only after inspecting a pinned archive or authoritative provider documentation and recording evidence references.

Coverage states:
- `not_assessed`: no competition/season coverage has been established.
- `candidate_unverified`: a competition is a plausible source candidate, but its contents have not been verified.
- `verified`: source files or authoritative documentation establish the competition mapping; an evidence reference is mandatory.

Rights states are independent of coverage. In particular, Football-Data.co.uk and Open-matchday remain `research_only_permission_required`; a verified competition mapping does not grant commercial model-training or paid-product rights. A source cannot enter the commercial corpus until its rights status is reviewed and explicitly approved.

The source coverage loader rejects unknown source IDs, unknown competition IDs, duplicate source entries, and verified mappings without evidence references. It does not infer season coverage from a provider name or from the global competition inventory.
