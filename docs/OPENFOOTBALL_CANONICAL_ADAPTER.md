# OpenFootball canonical v2 adapter

The archive batch importer emits source-native JSONL. This adapter is the
separate, explicit bridge into canonical-match-v2 CSV.

## Required inputs

- Batch JSONL from `omegaplus-import-openfootball-archive`.
- Its acquisition manifest containing the immutable 40-character commit SHA.
- A reviewed competition map keyed by the exact Football.TXT competition header.
  Each entry must explicitly provide `competition_id`, `country`, and `season`.
- An explicit retrieval timestamp including timezone.
- An explicit upstream licence label supplied only after source terms review.

Example competition map:

```json
{
  "Nigeria Professional League": {
    "competition_id": "nga1",
    "country": "Nigeria",
    "season": "2024-25"
  }
}
```

## Command

```bash
omegaplus-canonicalize-openfootball \
  --input data/intermediate/openfootball-world.jsonl \
  --manifest data/raw/openfootball-world.zip.manifest.json \
  --competition-map config/openfootball_competitions.reviewed.json \
  --retrieved-at 2026-12-15T08:00:00Z \
  --upstream-licence "reviewed licence identifier" \
  --output data/canonical/openfootball-v2.csv
```

## Safety boundaries

Football.TXT kickoff times are source-local and the source timezone is not
verified. All converted records therefore use `date_precision=date` and
`kickoff_utc=null`, even when the source row contains a local clock time.
The source-native JSONL must be retained as the lossless sidecar; it preserves
the local kickoff string, source path, source line, and parser timezone status.
No timezone is inferred, no team alias is guessed, and competition metadata is
never inferred from filenames.

The canonical row's upstream URL points to the exact pinned GitHub source file
and line. The adapter refuses unknown competition headers, missing licence
labels, invalid source provenance, duplicate source row IDs, and non-immutable
commit identifiers.

Canonical inclusion does not establish data completeness, correctness, a
licence grant, or training eligibility. The supplied licence label is provenance
only; the separate training-licence allowlist remains authoritative.
