# Immutable source artifact archive

The ingestion worker now archives the exact bytes of the adapter's acquired source file before canonical normalization. The archive is content-addressed by SHA-256 and separated by a hash of the registered source identifier. A JSON sidecar records the source identifier, original filename, byte count, media type, digest, artifact kind, and archive timestamp.

Repeated ingestion of the same bytes for the same source is idempotent; the first archive timestamp is retained. The worker verifies the archived digest against the source-file digest in the canonical import manifest, detecting a source file that changes between archival and import. The resulting blob and metadata paths and digest are recorded in the ingestion ledger result.

## Scope and limitations

This stores the exact local input file consumed by the current CSV adapter. It is **not** an HTTP response archive, does not capture request URLs, headers, status codes, provider cursors, or API response timing, and does not create evidence of provider licensing or model-training permission. Future network adapters must explicitly preserve their raw response bytes and transport metadata; they must not label a normalized CSV export as a raw HTTP response.

Files are made read-only after creation as a local safeguard. Production deployments still need durable object storage, access controls, retention policy, backup/restore testing, and tamper-evident audit controls.