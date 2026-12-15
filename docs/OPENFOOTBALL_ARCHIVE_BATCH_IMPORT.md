# OpenFootball Archive Batch Import

This stage consumes an already acquired OpenFootball ZIP plus its acquisition
manifest. It does not download, alter, or extract the raw archive to disk.

## Command

```bash
omegaplus-import-openfootball-archive \
  --archive data/raw/openfootball-world-<commit>.zip \
  --output data/intermediate/openfootball-world.jsonl
```

The default manifest path is the archive filename followed by
`.manifest.json`. The manifest SHA-256 must match the raw archive and it must
contain a repository/source identifier and full 40-character commit SHA.

## Safety and output

- ZIP CRC is checked before processing; member paths are checked for traversal
  and symbolic links are rejected.
- Member count, individual text-file size, total text bytes and raw archive
  size are bounded.
- Only UTF-8 Football.TXT-like `.txt` members are candidates. Non-matches are
  skipped; malformed encodings or rows are recorded in the report.
- Each JSONL match retains its archive-relative source path, source line,
  source ID and deterministic row hash.
- A companion `.report.json` records archive checksum, upstream repository
  and commit, file/match counts, ignored rows and errors.
- Timezone conversion and team alias resolution are not performed.
- Output is marked not training-approved. A successful parse is not evidence
  of season completeness, statistical quality, licensing approval or
  commercial model-training permission.

The raw archive and acquisition manifest remain the authoritative inputs.
Football-Data.co.uk and Open-matchday are not parsed by this OpenFootball
adapter; their formats and rights require separate adapters and review.
