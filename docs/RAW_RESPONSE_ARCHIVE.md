# Immutable raw provider-response archive

## Purpose

The Phase 2 raw archive stores response bodies exactly as received, without
normalization, and records an immutable capture manifest. Payloads are
content-addressed by SHA-256 and deduplicated per registered source. Capture
manifests retain the capture ID, source ID, retrieval timestamp, content type,
byte length, digest, and caller-supplied non-secret metadata.

## API

```python
from datetime import datetime, timezone
from omegaplus_engine.data.raw_archive import RawResponseArchive

archive = RawResponseArchive("var/raw-provider-responses")
capture = archive.store(
    source_id="approved-source-id",
    capture_id="provider-batch-or-unique-capture-id",
    body=response_body_bytes,
    content_type="application/json",
    retrieved_at_utc=datetime.now(timezone.utc),
    metadata={"http_status": 200, "endpoint_id": "fixtures-v1"},
)
archive.verify(capture)
```

The caller must supply response bytes and a stable, unique capture ID. This
module performs no network requests and does not infer source permissions.
Store only metadata approved for retention. Never include credentials,
authorization headers, signed URLs, or personal data.

## Integrity and immutability

- Raw body files are keyed by their SHA-256 digest.
- Publication uses an atomic no-overwrite filesystem operation.
- Reusing a capture ID with different content or metadata fails closed.
- Capture manifests are immutable; corrected or repeated responses require a
  new capture ID.
- Verification checks body digest, byte length, and capture identity.
- Filesystem permissions, encryption at rest, retention, backup, and access
  control remain deployment responsibilities.

## Not included

This is a storage primitive, not a provider adapter, HTTP client, rate limiter,
incremental fixture cursor, result-correction reconciler, or production
activation. Provider terms and source-purpose approvals remain independent
gates. Worker integration must pass the original response bytes to this
archive before parsing or canonicalization.
