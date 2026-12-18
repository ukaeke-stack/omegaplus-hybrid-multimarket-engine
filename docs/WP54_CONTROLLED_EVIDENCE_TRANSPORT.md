# WP54 — Controlled provider evidence transport boundary

## Implemented
- Added an injected-fetcher transport boundary; no default HTTP client or automatic crawling is enabled.
- HTTPS host allowlist, exact registered URL, and rejection of credentials, query strings, fragments, and unapproved hosts.
- Hard timeout and response-size ceilings passed to the injected fetcher; oversized bodies fail closed.
- Redirects are not followed by this layer and are rejected by the existing exact-final-URL classifier.
- Per-host request pacing prevents repeated calls inside the configured interval.
- Transient failures produce a bounded retry-eligible timestamp with capped exponential delay. No retry loop runs inside a request.
- Exception text and response bodies are not written to the audit ledger by this module.
- Unit tests use injected fake fetchers only; no live provider is contacted.

## Operational boundary
This is an opt-in transport boundary, not evidence of provider permission. An operator must configure a host allowlist only after confirming access is permitted. Provider terms/API rights approval remains separate and is not inferred from public reachability. The transport does not bypass authentication, paywalls, robots/access restrictions, or rate limits. No credentials, cookies, or custom headers are accepted by the interface. Integration with the WP53 baseline/audit registry remains an explicit caller responsibility; provider activation, production polling, and wagering remain disabled by this work package.
