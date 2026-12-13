# Dataset provenance and integrity verification

Each import manifest records both the SHA-256 digest of the original source
file and a canonical digest of normalized match records. The source digest
detects byte-level changes to the imported file. The canonical digest is
stable across record ordering and detects changes to normalized fixture fields.

Use `verify_import_manifest(manifest, source_path, records)` before reusing
an imported snapshot. Pass `expected_source_id` when the caller knows which
registered provider is expected. Verification fails closed on schema, source
identity, source bytes, row count, or canonical-record digest mismatches.

These hashes establish integrity, not truth. They cannot prove that scores are
correct, coverage is complete, the provider is licensed for a use, or that two
providers agree. Those checks remain separate gates.
