# WFD canonical v2 import

The WFD source-native CSV adapter is now connected to a separate canonical v2
import pipeline. This deliberately does not convert date-only records into the
legacy v1 `MatchRecord` format.

## Requirements

1. Obtain the official WFD v1.0.0 CSV release from the dataset publisher.
2. Independently verify the SHA-256 digest of the exact downloaded file.
3. Review the CC BY 4.0 release attribution and every row's upstream licence.
4. Enable `world_football_database_v1` in the source registry only after that
   review.
5. Keep the training licence allowlist empty until the intended use is cleared.

The active registry keeps WFD disabled by default.

## Import command

```bash
omegaplus-import-wfd \
  --input data/raw/wfd-v1.0.0.csv \
  --expected-sha256 <independently-verified-sha256> \
  --registry config/data-sources.json \
  --output artifacts/wfd-v1.0.0
```

To explicitly mark a row-level licence as training-eligible after review, pass
its exact recorded string:

```bash
omegaplus-import-wfd \
  --input data/raw/wfd-v1.0.0.csv \
  --expected-sha256 <independently-verified-sha256> \
  --registry config/data-sources.json \
  --output artifacts/wfd-v1.0.0 \
  --approve-training-licence CC0
```

The command writes:
- `canonical-match-v2.csv`: date precision, optional kickoff, scores,
  competition metadata, upstream attribution/licence, and physical source row;
- `wfd-release-manifest.json`: release identity, source and canonical hashes,
  date precision counts, and row-level licence audit.

The import performs a canonical v2 write/read content-hash verification. The
row-level training allowlist defaults to empty; the dataset's overall CC BY 4.0
release label does not silently override individual upstream licence metadata.

## Modeling boundary

- Timestamp-precision rows can be bridged into kickoff-ordered features.
- Date-only rows are preserved for descriptive analysis but cannot enter
  kickoff-ordered training or historical odds matching.
- The importer does not establish result publication timestamps or result
  correction history. WFD results therefore do not, by themselves, satisfy the
  strict availability-aware walk-forward requirement.
- No real WFD release has yet been downloaded, checksum-verified or imported.
