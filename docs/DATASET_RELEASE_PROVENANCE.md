# Dataset release provenance manifests

A source-registry entry describes a provider. A release manifest describes one
specific downloaded artifact. Both are required before historical ingestion.

## Required evidence

Each manifest records:

- exact registered source ID and publisher release/version identifier;
- timezone-aware retrieval timestamp, normalized to UTC;
- source URL and SHA-256 of the exact raw bytes;
- raw byte size and observed record count;
- observed minimum/maximum match dates;
- observed canonical competition IDs and season IDs;
- retrieval method and normalization/schema version;
- a snapshot of required attribution wording;
- licence evidence references and row-level licence notes where applicable;
- manifest schema version.

Coverage fields must come from inspection of the actual release, not publisher
marketing claims or assumptions. Unknown or unreviewed licence details must
remain explicitly unresolved in the review record; this manifest does not
convert unknown rights into permission.

## Example workflow

1. Download a source artifact without modifying it.
2. Preserve the raw artifact in immutable storage.
3. Calculate its digest with `sha256_file(path)`.
4. Independently inspect the artifact to establish byte size, row count, date
   range, competition IDs and season IDs.
5. Review release-specific terms and row-level licences; retain evidence.
6. Construct and validate `DatasetReleaseManifest`.
7. Write the manifest to a new path. The writer refuses to overwrite an
   existing file.

The module provides deterministic JSON serialization and strict schema
validation. It does not fetch URLs, download data, inspect CSV semantics,
verify licence evidence, authenticate retrieval timestamps, or guarantee
storage immutability. Those are separate operational controls.

## Release identity

The logical release key is `(source_id, source_release)`. A release key should
not be silently reused for changed bytes. If a publisher silently replaces a
file without changing its release label, preserve a distinct incident/revision
record and investigate rather than overwriting the original manifest. Compare
the SHA-256 digest and retain both raw artifacts.

No third-party dataset is bundled or imported by this feature.
