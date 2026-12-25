# Canonical imported dataset snapshots

A successful registered-source import now writes a deterministic
`normalized-matches.csv` alongside the original-source manifest and quality
reports. Records are sorted by match ID and serialized with the canonical
schema. The pipeline reloads the snapshot and compares its canonical SHA-256
fingerprint with the records returned by the adapter before reporting success.

The manifest retains the digest of the original provider file and the digest
of the normalized records. This creates two distinct audit points: original
source bytes and the normalized dataset used by downstream training.

Snapshot verification detects accidental or unauthorized content changes;
it does not establish factual score correctness, provider licensing, or
complete competition coverage. Keep original source files and manifests
together as an immutable import package.
