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
