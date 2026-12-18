# Canonical match observation store

CanonicalMatchStore persists validated MatchRecord observations in SQLite.
It is separate from the prospective forecast ledger and does not select a winning
source or certify provider authenticity.

## Data guarantees

- Source observations are append-only; database triggers reject updates/deletes.
- Exact duplicate observations are idempotent.
- A later provider correction is stored as a new observation, preserving the prior
  score and retrieval timestamp.
- Kickoff and retrieval timestamps must be timezone-aware and are normalized to UTC.
- The store records source identity and a SHA-256 fingerprint for each observation.
- WAL mode is enabled for file-backed databases.

## Example

    from omegaplus_engine.data.match_store import CanonicalMatchStore

    store = CanonicalMatchStore("/var/data/omegaplus-matches.sqlite")
    try:
        result = store.record_observation(match_record)
        history = store.observations_for_match(match_record.match_id)
    finally:
        store.close()

This is a local persistence primitive, not a production backup strategy. Backups,
restore drills, provider ingestion, and cross-source result reconciliation remain
separate work items. Never use a single provider observation as independently
verified settlement evidence.
