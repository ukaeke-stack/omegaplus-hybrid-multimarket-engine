# WP61 — Quarantine recovery state guard

## Change
Quarantine recovery now reads the provider's quarantine and lease fields inside
the same immediate SQLite transaction used for the state transition. Recovery
fails closed if a quarantined provider still has either a lease token or lease
expiry recorded. The state update also predicates on the provider remaining
quarantined and lease-free; an unexpected row count aborts the transaction.

## Why
The normal quarantine path releases its lease. A retained lease in quarantined
state is therefore inconsistent persisted state. Silently clearing quarantine
could allow an orphaned worker and a newly scheduled worker to operate against
the same provider concurrently.

## Evidence
Tests cover rejection without state/event mutation when a lease is retained,
and the normal authorized recovery path with an append-only review event.

## Boundary
This guards local SQLite state consistency. It does not establish reviewer
identity; deployments must still connect the injected authorizer to a trusted
identity and role system. It does not connect a live provider or enable polling
for an unapproved source.

## Audit integrity extension

Provider poll events now carry a SHA-256 hash and the previous event hash. New
poll success, failure, quarantine, and recovery events are appended in event-ID
order within the existing state transaction. Existing databases are upgraded
by backfilling hashes in event order. `verify_event_chain()` checks the full
chain and detects changed fields, missing links, or reordered events.

This is tamper-evident, not tamper-proof: a privileged actor able to rewrite the
database and recompute the entire chain can defeat it. There is no external
signed checkpoint or remote immutable archive in this work package.
