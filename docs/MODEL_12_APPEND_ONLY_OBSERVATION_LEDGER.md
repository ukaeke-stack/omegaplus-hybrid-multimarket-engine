# MODEL-12 append-only observation ledger

## Purpose

The WFD archive cannot establish when historical results first became available.
This ledger provides a prospective evidence trail: it records what this
pipeline actually received, the UTC observation time, collector version,
endpoint, provider revision/state, kickoff value when supplied, exact raw
payload bytes, and a SHA-256 digest.

It does not create historical point-in-time evidence and does not make any
provider eligible by itself.

## Invariants

- Every distinct payload version is inserted as a new event; prior events are
  never overwritten.
- SQLite triggers reject UPDATE and DELETE against the observation table.
- An identical retry with the same source, record ID, observation time, and
  payload digest is idempotent.
- All observation and kickoff timestamps must be timezone-aware and are stored
  in UTC. The source endpoint must use HTTPS.
- Queries at cutoff T expose only events whose pipeline observation time is
  no later than T. The latest-version query selects the last captured state
  available at that cutoff.
- The exact response body is retained as bytes; the digest permits later
  integrity checks. HTTP status and an allowlisted set of non-secret response
  headers (content type, date, ETag, Last-Modified, cache directives, and
  provider/request revision identifiers) are retained. Authorization,
  cookies, and unapproved headers are discarded.
- Existing ledger databases receive additive schema migration for the HTTP
  response metadata columns; existing observation rows are retained.

## Limitations and operational requirements

This is a local SQLite storage primitive, not yet a production ingestion
service. It has no provider adapters, scheduler, distributed writer protocol,
encryption-at-rest policy, retention/legal controls, backup/restore process,
monitoring, or independent timestamp attestation. SQLite triggers protect
against ordinary application updates/deletes, not a privileged operator who
can replace the database file or alter its schema.

Before operational deployment, add signed or externally anchored capture
manifests, durable backups, access controls, provider-specific rights review,
and a provider-specific network adapter that stores the unmodified HTTP
response before parsing. The repository still has no approved live provider
adapter; this change only improves the storage envelope for a future adapter.
A provider's updated_at or last_processed_at must not be treated as the
pipeline's first-observed timestamp.

## Validation boundary

A historic bulk file first ingested now becomes usable by this pipeline no
earlier than that first observation. Only prospective captures can establish
the pipeline's own point-in-time knowledge sequence. This ledger alone does
not establish chronological validation, predictive accuracy, forecasting
authorization, or production readiness.
