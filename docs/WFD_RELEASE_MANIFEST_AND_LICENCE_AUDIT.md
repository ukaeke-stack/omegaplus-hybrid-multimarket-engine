# WFD release manifest and row-level licence audit

The WFD adapter verifies a caller-supplied SHA-256 digest before parsing. After conversion
to canonical v2 records, `omegaplus_engine.data.wfd_release` can create a release manifest
that records the dataset version, DOI, dataset URL, declared release licence, source-file
checksum, canonical-record checksum, retrieval timestamp, row count, and date-precision
counts.

## Row-level rights handling

The dataset's declared CC BY 4.0 release licence is recorded separately from each
record's `upstream_licence`. The audit counts exact row-level licence strings and checks
that attribution fields are present. It does not infer that a dataset-level licence
overrides upstream terms.

No row is considered approved for model training by default. An operator must pass an
explicit `approved_training_licences` allowlist after reviewing the actual terms and
attribution obligations. This allowlist is a workflow control, not a legal determination.
Rows outside the allowlist remain marked for review.

## Example

```python
from datetime import datetime, timezone
from omegaplus_engine.data.wfd_release import (
    build_wfd_release_manifest,
    write_wfd_release_manifest,
)

manifest = build_wfd_release_manifest(
    "data/raw/wfd-release.csv",
    canonical_records,
    retrieved_at_utc=datetime.now(timezone.utc),
    # Keep empty until row-level terms have been reviewed and approved.
    approved_training_licences=(),
)
write_wfd_release_manifest(manifest, "data/manifests/wfd-release.json")
```

The manifest builder does not download data, verify an externally published checksum,
or enable the source registry. It hashes the local file and canonical records. A real
release must still be acquired from an authoritative location and its expected digest
verified independently before parsing. The source remains disabled until that work and
the row-level rights review are complete.
