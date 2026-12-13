# Provenance-bound historical match import batches

Use `omegaplus_engine.data.import_batch.load_match_import_batch` to create a
single immutable object containing canonical parsed `MatchRecord` rows and
the `SourceFileManifest` for the unchanged provider export.

The helper parses through the strict CSV contract, records the parsed row
count, and computes the source SHA-256 and byte size. It fingerprints the file
before and after parsing and fails if the fingerprints differ. The manifest
retrieval timestamp is supplied by the caller and must be timezone-aware.

This binds the parsed batch metadata to a byte fingerprint; it does **not**
prove provider authenticity, licensing, completeness, factual correctness,
or that the caller-supplied retrieval time is true. Preserve the original
export in controlled storage. Do not treat this helper as a substitute for
cross-provider reconciliation, match-identity resolution, score verification,
or temporal-leakage checks.
