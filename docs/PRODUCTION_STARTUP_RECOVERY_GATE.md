# Production startup recovery gate

The production service entry point must reconcile durable captured observations
and training handoffs before starting scheduled provider polling. The
`run_production_service` coordinator executes the bounded recovery cycle first,
then refuses to start the discovery supervisor if any observation processing
failure, lease loss, or training-handoff failure is reported.

This ordering prevents a fresh polling cycle from running while known durable
recovery work has failed. Recovery remains replayable across process restarts;
the independent SQLite stores provide at-least-once handoff semantics, not a
cross-database transaction or exactly-once training execution.

The coordinator does not create provider credentials, approve providers, launch
model training, place wagers, or deploy releases. It runs on one host and still
requires an external process supervisor, durable storage, and a single active
scheduler instance. A clean startup recovery result is not evidence that a
provider is licensed or that any model has passed promotion gates.
