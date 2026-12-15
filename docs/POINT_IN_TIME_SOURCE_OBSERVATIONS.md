# Point-in-Time Source Observation Contract

## Purpose
This contract extends match-result form features to sourced observations such as team/player statistics, lineups, injuries and suspensions, pre-match odds, news, weather and match events. It is a data contract only: it does not connect providers or assert that any provider supplies these fields.

## Required evidence
Every observation carries a stable observation ID, target match, domain, feature key, entity scope, value, observed timestamp, independently evidenced available timestamp, source ID and URL, licence reference, availability-evidence reference, and commercial-use status.

The availability timestamp records when the fact was actually available to the prediction process. A later retrieval timestamp cannot be used as a substitute. Availability evidence must be retained by the ingestion adapter; a caller-entered timestamp without supporting evidence is not sufficient operational proof.

## Selection rules
- Both observed_at and available_at must be strictly earlier than the prediction cutoff.
- Only the requested target match is selected.
- Commercial prediction selection is fail-closed: only commercial_approved records pass.
- Unknown or restricted permissions are excluded. Restricted records cannot be forced through an override.
- Optional max_age filters stale observations using available_at.
- Numeric zero and null remain distinct; non-finite numbers are rejected.
- Provenance is retained in output and results are sorted deterministically.

## Provider and model boundaries
The contract does not approve a provider, license, retention practice, or commercial ML use. The source registry and legal/contract review remain authoritative. Do not register a provider as approved merely because an endpoint is accessible. Do not ingest or train from Open-matchday or any other source lacking explicit commercial permission.

No live API, scraping, downloads, model training or forecasts are added by this increment. In-play odds and match events are represented as possible domains but must be separately excluded from pre-match datasets unless their event timestamps and market phase are validated.
