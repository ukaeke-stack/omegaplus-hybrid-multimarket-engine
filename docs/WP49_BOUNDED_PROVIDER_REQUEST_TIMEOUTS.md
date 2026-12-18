# WP49 — Bounded Provider Request Timeout Contract

## Problem
The scheduled poller renewed its lease while waiting for a synchronous adapter. That protects lease ownership but does not stop a stalled network request. A heartbeat thread is not a request timeout; an indefinitely blocked adapter can still occupy a worker forever.

## Change
The scheduled discovery cycle now supplies each adapter call with an explicit finite `timeout_seconds` keyword. The default request budget is 20 seconds and can be configured with `provider_request_timeout_seconds`. Zero, negative, non-numeric, boolean, NaN, and infinite values are rejected before polling begins. Both normal-offer and ledger snapshot calls receive the same budget.

Scheduled adapters must implement the timeout-aware contract and apply the budget to their actual transport (normally finite HTTP connect and read timeouts). An adapter that does not accept the keyword fails closed and its response is not admitted to discovery or evidence capture.

## Important limitation
Passing a timeout argument is a contract, not a mechanism that can forcibly interrupt arbitrary Python code. The engine cannot prove that a third-party adapter honors it. Each concrete adapter still requires implementation review and transport-level tests proving connect/read bounds. No provider adapter or live source is represented as integrated by this change. The non-scheduled legacy helper remains outside this timeout contract.

## Safeguards
Provider allowlisting, candidate review, commercial/retention rights checks, authorization windows, response conformance, validation-before-capture, quarantine, and bounded retry backoff remain in force. No automatic provider approval, model promotion, production deployment, or wagering is enabled by this work package.
