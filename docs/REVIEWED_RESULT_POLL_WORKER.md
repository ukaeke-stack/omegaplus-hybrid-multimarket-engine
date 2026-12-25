# Lease-fenced reviewed result-poll worker

The worker orchestrates the reviewed dispatcher using the existing
`ProviderPollingRegistry` durable lease implementation. It is disabled by
default and requires an explicit enabled flag.

## Invocation contract

A supervisor must supply a finite batch of `DiscoveredProviderFixture`
records from a separately reviewed discovery source. This component does not
perform discovery, fuzzy matching, or schedule itself. Every API-Football
fixture must have a latest approved record in `FixtureBindingRegistry`.

## Lease behavior

- Registers an allowlisted worker identity in the scheduler database.
- Claims one due lease before dispatch.
- Renews the lease on a heartbeat thread while polling is in progress.
- Checks lease ownership before every fixture.
- Stops starting new fixture requests after heartbeat failure or lease loss.
- Finishes the lease with a bounded error code; provider exception messages
  and credentials are never written to worker health state.

A request already in flight when a lease is lost cannot be cancelled by this
orchestration layer. The poller's configured HTTP timeout and retry limit bound
that operation; its append-only transport evidence may still be recorded.
No subsequent fixture is dispatched after lease loss is detected.

## Operational boundary

SQLite leases are single-host coordination. Run one worker replica against a
persistent scheduler database. This is not a distributed multi-host queue.
Graceful process shutdown is owned by the supervisor; terminating the process
does not erase the durable lease, which expires and becomes claimable later.

The worker does not enable itself, provision credentials, run provider
discovery, train models, authorize forecasts, deploy models, or place wagers.
The first observed completed result remains an upper bound on availability,
not a publication timestamp.


## Supervisor integration

The data-acquisition supervisor now has an additional opt-in stage controlled by
`OMEGAPLUS_REVIEWED_RESULT_POLLING_ENABLED` (default: `false`). When enabled,
each cycle performs the following sequence:

1. Fetches fixtures for the current calendar date in the configured
   `OMEGAPLUS_STATISTICS_TIMEZONE` (default `Africa/Lagos`).
2. Appends fixture observations and an ingestion-run summary to the canonical
   fixture store.
3. Writes an immutable discovery snapshot from fresh, exact API-Football IDs.
4. Supplies only that snapshot's candidates to the lease-fenced worker.
5. The worker dispatches only candidates with a latest approved exact binding.

The observation retrieval time is evidence of when this collector saw fixture
metadata. It is not a result-publication timestamp and does not make a record
eligible for point-in-time training.

When enabled, `APIFOOTBALL_KEY` must be configured. The following paths default
to persistent files under `/data` and can be overridden:

- `OMEGAPLUS_FIXTURE_DB`: `/data/omegaplus-fixtures.sqlite`
- `OMEGAPLUS_FIXTURE_DISCOVERY_DB`: `/data/omegaplus-discovery.sqlite`
- `OMEGAPLUS_RESULT_POLL_LEDGER_DB`: `/data/omegaplus-result-polls.sqlite`
- `OMEGAPLUS_FIXTURE_BINDINGS_DB`: `/data/omegaplus-fixture-bindings.sqlite`
- `OMEGAPLUS_REVIEWED_POLL_SCHEDULER_DB`: `/data/omegaplus-reviewed-poll-scheduler.sqlite`

Cadence and lease controls are `OMEGAPLUS_REVIEWED_POLL_INTERVAL_SECONDS`
(default 300), `OMEGAPLUS_REVIEWED_POLL_LEASE_SECONDS` (default 120), and
`OMEGAPLUS_REVIEWED_POLL_HEARTBEAT_SECONDS` (default 20). The supervisor
reports only bounded status and error-class fields. Unreviewed fixtures are
skipped; this integration does not automatically approve bindings.

This stage has not been enabled against a live provider account as part of this
change. It remains disabled unless an operator explicitly sets the flag.


### Discovery-to-poll provenance linkage

Each snapshot candidate now carries its immutable discovery snapshot ID, source
fixture-observation ID, and observation fingerprint into the reviewed dispatcher.
For every actual HTTP attempt, the result-poll ledger stores these values in its
provenance JSON alongside the adapter and transport identifiers. This makes a
poll auditable back to the exact fixture observation that admitted it to the
candidate batch. It does not establish when a final result first became public
and must not be treated as publication-time evidence.
