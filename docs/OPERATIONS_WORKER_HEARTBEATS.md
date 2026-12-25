# Data-acquisition supervisor process heartbeats

## Purpose

The worker heartbeat ledger records periodic events emitted by the data-acquisition supervisor process itself. It is distinct from provider polling leases, ingestion events, result-poll attempts, and child worker outcomes.

The supervisor heartbeat contains:
- stable worker name;
- unique process-instance ID;
- monotonically increasing sequence;
- process lifecycle status (`running`, `stopping`, `stopped`);
- observation timestamp and startup timestamp;
- configured heartbeat interval;
- allowlisted configuration booleans for results/statistics worker enablement.

It does not store process IDs, hostnames, credentials, provider payloads, or arbitrary environment variables.

## Producer behavior

`WorkerHeartbeatEmitter` records an initial `running` event, emits periodic events from a background thread independent of the main worker cycle, and records `stopping` and `stopped` during orderly shutdown. A unique instance ID separates restarts. Sequence numbers are contiguous and authoritative for ordering.

Heartbeat timestamps are observation times sampled before persistence; they are not database commit timestamps. If persistence fails, the emitter retains an in-memory error code and subsequent heartbeat attempts continue. The read model will eventually classify the last persisted running event as stale.

The data-acquisition supervisor writes heartbeat events into the configured scheduler SQLite database. This integration does not activate the supervisor or enable either child collector; existing enablement flags remain unchanged.

## Freshness interpretation

For the latest event per instance:
- `fresh`: running status and heartbeat age at or below the configured threshold;
- `stale`: running status and heartbeat age above the threshold;
- `clock_skew`: the observation timestamp is in the future relative to evaluation;
- `terminal`: stopping or stopped lifecycle state.

A fresh heartbeat proves only that the independent heartbeat thread in the supervisor process emitted a recent event and the event was persisted. It does not prove that the supervisor's main loop is progressing, a child worker completed its task, a provider is reachable, the process is not deadlocked between heartbeats, or data is complete. A stale heartbeat is a monitoring signal, not definitive proof that the process is dead.

## Integrity and access

The SQLite ledger is append-only. Exact event replay is idempotent, event IDs and per-instance sequence numbers are unique, and lifecycle transitions are constrained. Worker name, startup timestamp, interval and configuration snapshot remain constant for one instance.

Admin reads use file-backed SQLite read-only mode and never create a missing database. The read model exposes latest instance status, recency, configuration booleans and event counts; it does not expose credentials or mutate heartbeat state.

## Deployment limits

The producer is integrated into the data-acquisition supervisor source but remains unactivated until that worker is deployed with its existing configuration. The scheduler database must be persistent and writable by the supervisor. Multi-instance production storage, backup/restore, retention and alert routing remain separate work.
