# Account-scoped forecast and settlement restoration

Published forecasts, reviewed fixture bindings, and verified settlement records are scoped by account identifier. Forecast and binding records are append-only at the application database layer. Settlement is restricted to the Over 2.5 market and derives the binary outcome from the recorded full-time score (three or more total goals wins).

Settlement requires a forecast owned by the account, matching market and candidate identifiers, a reviewed canonical fixture binding, and non-empty source provenance. The result-evidence and consensus layers validate signed provider payloads and independent source groups before the account settlement writer records a result.

These SQLite controls prevent ordinary application UPDATE/DELETE operations; they are not tamper-proof against direct database-file control. The authenticated API must enforce account identity and authorization before calling ledger methods. This restoration is not production approval and does not enable live settlement until tests and release gates pass.
