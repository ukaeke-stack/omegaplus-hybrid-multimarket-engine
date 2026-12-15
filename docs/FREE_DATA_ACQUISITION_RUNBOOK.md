# Free Football Dataset Acquisition Runbook

## Scope

This runbook begins the no-subscription historical-data phase. It deliberately separates obtaining immutable source bytes from parsing, normalization, quality approval and training eligibility.

## Approved first source set

- `openfootball/world` — CC0, includes African competition directories such as Nigeria, Egypt, Morocco and Algeria.
- `openfootball/england`, `openfootball/europe`, `openfootball/football.json`, `openfootball/worldcup`, `openfootball/worldcup.json`, `openfootball/leagues` — public-domain/CC0 repositories, each to be audited for exact competition and season coverage.

The downloader allowlist is intentionally narrow. Add a repository only after its own licence and source provenance are checked. WFD is handled by the existing checksum-gated WFD adapter and must retain CC BY 4.0 attribution and upstream metadata; its bulk/commercial reuse terms require separate review, so it is not silently included in this CC0 allowlist.


## Restricted research sources (tracked, not commercially cleared)

These two sources remain in the research inventory as requested, but they are **not** part of the commercial-training acquisition allowlist:

- **Football-Data.co.uk** — free historical results/odds files are subject to the provider's stated personal/academic research restriction. Do not ingest these records into a model, commercial prediction product, paid-access service, or redistributed dataset unless the provider grants explicit written permission covering those uses.
- **open-matchday** — its stated terms restrict use to non-commercial purposes and prohibit commercial resale/sublicensing or charging for access. Do not use its records to train or operate the paid OMEGAPLUS product unless the rights holder grants explicit written permission covering commercial model training and derived prediction services.

They may be investigated for schema/coverage and tracked as candidate sources. Any permitted non-commercial evaluation must be isolated from the commercial corpus, carry source-level provenance and licence metadata, and never flow into commercial model training by default. A source being free to download does not mean it is free for commercial use.

**Gate:** these sources become commercially eligible only after documented written permission is reviewed and recorded. Until then, their status is `research_only_permission_required`, not `training_approved`.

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

## No-budget data boundary

These public-domain result repositories provide a starting results/fixtures corpus. They do not automatically supply historical odds, xG, injuries, lineups or all advanced statistics. No synthetic values may be added to fill those gaps. No model-performance claim is justified until real records are imported, audited and evaluated chronologically.
