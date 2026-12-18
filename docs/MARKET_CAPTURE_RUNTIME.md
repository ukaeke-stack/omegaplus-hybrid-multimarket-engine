# Market discovery and capture runtime

This runtime is intentionally fail-closed. A scheduled discovery cycle validates the complete provider snapshot, provider authorization, observation freshness, and capture authorization before writing any market observation. Invalid or stale snapshots are quarantined; the observation ledger must remain unchanged for a rejected snapshot.

The observation ledger stores exact provider payload bytes, SHA-256 digests, capture timestamps, HTTPS endpoint provenance, and allowlisted response headers. Authorization references and validity bounds are recorded together when supplied. Batch writes are transactional. SQLite triggers reject ordinary application updates and deletes; they do not defend against an operator who can replace or edit the database file.

Provider polling and discovery do not establish the truth of a market offer or authorize wagering. Provider contracts, rights review, and explicit capture authorization remain prerequisites. No live provider key is stored in this repository.
