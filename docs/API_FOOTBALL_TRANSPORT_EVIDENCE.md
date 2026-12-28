# API-Football transport and result evidence

## Scope

The transport and fixture-result capture adapters are opt-in. They do not schedule collection, start provider requests at application startup, or enable historical backfill. The repository does not automatically instantiate them in a production worker.

Only enable a live collector after provider entitlement, request budget, retention, storage capacity, and collection authorization have been reviewed.

## Evidence layers

1. **Request-level transport ledger** records each attempt under one request UUID and a sequential retry index. It retains exact HTTP response bytes, their SHA-256 digest, HTTP status, request start, response receipt, and ledger-recorded timestamps.
2. **Fixture-level result-poll ledger** binds the final successful page response to each validated fixture returned by that page. Every fixture row points back to the same request and transport-attempt IDs.

A failed request is recorded only at request/page scope. It is never assigned to fixture IDs. A body-read failure after HTTP headers arrive is distinct from a connection failure: it retains the observed HTTP status and receipt time, but does not invent response bytes.

## Optional wiring

The following is an operator-run example, not an active schedule. It requires the API key to be supplied through the service environment as `APIFOOTBALL_KEY`.

```python
from omegaplus_engine.data.api_football import ApiFootballClient
from omegaplus_engine.data.api_football_result_poll_capture import ApiFootballResultPollCapture
from omegaplus_engine.data.provider_transport_attempt_ledger import ProviderTransportAttemptLedger
from omegaplus_engine.data.result_poll_ledger import ResultPollLedger

transport_ledger = ProviderTransportAttemptLedger("data/prospective_transport.sqlite")
result_ledger = ResultPollLedger("data/prospective_results.sqlite")

client = ApiFootballClient(transport_attempt_ledger=transport_ledger)
capture = ApiFootballResultPollCapture(
    client,
    transport_ledger,
    result_ledger,
)

# This call performs a live provider request. Do not invoke it from an
# unattended worker until collection is explicitly authorized and configured.
capture.fetch_and_record_page(
    "YYYY-MM-DD",
    page=1,
    timezone_name="Africa/Lagos",
)
```

The canonical-fixture resolver is optional. If supplied, every resolved ID must be a non-empty string. The complete page and all mappings are validated before fixture rows are inserted. Fixture rows from a page are committed in one SQLite transaction.

## Interpretation limits

- `request_started_at_utc` and `response_received_at_utc` are transport-boundary observations.
- A result's first observed completed response gives a prospective availability upper bound. It is **not** a provider publication timestamp.
- The capture explicitly stores `publication_time_status=not_observed` and `research_eligible=false`.
- The provider response is page-level evidence. The same raw page bytes are retained on each fixture row; the adapter does not claim provider-signed fixture-level payloads.
- API-key values are never stored. Query values are not stored; a SHA-256 fingerprint and query parameter names are retained. The sanitized endpoint path is stored.
- A successful empty HTTP 204 response is retained at request level and produces no fixture rows.
- Historical backfill eligibility is not established by this adapter. It must remain excluded from point-in-time training unless independent, row-level availability evidence is obtained.

## Storage and operations

The SQLite ledgers are append-only and retain raw provider response bodies. Database growth, access controls, backup, retention, and disk capacity must be addressed before production use. This implementation does not create production databases, run scheduled requests, or configure deployment storage.
