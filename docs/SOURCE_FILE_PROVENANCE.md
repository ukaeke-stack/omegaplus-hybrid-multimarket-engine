# Source-file provenance manifest

`omegaplus_engine.data.source_manifest.build_source_file_manifest` computes a
streaming SHA-256 fingerprint and byte size for an unchanged provider export.
The returned immutable manifest records provider label, original basename,
fingerprint, retrieval timestamp, and the caller-supplied parsed record count.

The function does not copy, rewrite, authenticate, or archive the source file.
Keep original exports in controlled storage and retain the manifest alongside
the normalized dataset. A matching hash establishes byte identity only; it
does not establish provider authenticity, completeness, or correctness.
