# MODEL-44 — Portable signed checkpoint archive envelopes

MODEL-42 introduced detached signed audit checkpoints. MODEL-44 adds stable JSON
serialization and strict parsing so operators can export checkpoint envelopes
to an independent retention system.

The parser rejects duplicate JSON keys, unknown fields, missing fields, invalid
types and malformed signatures through the checkpoint schema validation.
Round-trip serialization preserves the exact signed metadata and signature.

This is an interchange format, not an archive service. It does not upload,
replicate, encrypt, timestamp, retain, or monitor checkpoint files. Production
must send exported envelopes to independently administered storage and verify
them against a trusted expected checkpoint or external monitor. A local file
beside the primary database does not establish an independent trust boundary.
