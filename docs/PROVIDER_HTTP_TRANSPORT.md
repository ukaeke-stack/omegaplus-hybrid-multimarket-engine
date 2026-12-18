# Provider HTTP transport reliability

## Scope

`RetryingProviderHttpClient` is a standard-library, GET-only transport for providers that have already passed the source registry and data-use approval process. It returns a `RawProviderResponse` compatible with `ArchivedResponseAdapter`. The adapter remains responsible for persisting and verifying exact response bytes before parsing.

## Endpoint security

- A registered `DataSource` is mandatory and its acquisition permission is checked before transport construction. A mandatory `ProviderEndpointPolicy` binds each source ID to an explicit set of exact hostnames.
- HTTPS is required; credentials in URLs, fragments, non-default ports, IP-literal hosts and wildcard allowlists are rejected.
- Host matching is exact. A source cannot use another source's host allowlist.
- Automatic redirects are disabled. A 3xx response fails closed; a redirect destination must be separately reviewed and explicitly configured before use.
- This is an application-layer allowlist, not a complete network egress firewall. Production deployments should also restrict outbound network access and validate DNS/egress behavior at the host boundary.

Example:

```python
policy = ProviderEndpointPolicy({
    "approved-source": frozenset({"api.provider.example"})
})
source = DataSource(
    source_id="approved-source",
    provider_name="Approved provider",
    source_type="official_api",
    enabled=True,
)
client = RetryingProviderHttpClient(
    source=source,
    endpoint_policy=policy,
)
```

The host list must come from reviewed provider configuration, not user-supplied fixture data or untrusted API responses.

## Reliability policy

- A finite request timeout is passed to the transport.
- Retryable statuses are 408, 429, 500, 502, 503 and 504.
- Other statuses, including redirects and authentication/authorization failures, fail immediately.
- Retry count is bounded (1–8 attempts).
- Backoff is exponential and capped. Numeric `Retry-After` values are honored but capped by the configured maximum.
- Network timeouts and URL/OS transport failures are retried within the same bound.
- Only GET is supported, avoiding automatic retries of non-idempotent writes.

## Data handling

- Response bytes are not decoded or rewritten.
- Only the HTTP status is copied into archive metadata. Response headers, request headers, URLs, query strings and credentials are not persisted.
- Failure messages exclude URL, headers, response bodies and exception text.
- Empty response bodies are rejected.
- The injected clock must provide a timezone-aware timestamp.

## Approval boundary

Endpoint allowlisting does not enable a source, approve collection, or grant retention, redistribution, research, model-training or commercial-use rights. The existing source registry and its separate purpose-specific approvals remain authoritative. No live provider is activated by this change.
