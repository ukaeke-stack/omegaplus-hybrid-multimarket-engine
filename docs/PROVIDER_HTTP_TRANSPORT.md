# Provider HTTP transport reliability

## Scope

```RetryingProviderHttpClient``` is a standard-library, GET-only transport for providers that have already passed the source registry and data-use approval process. It returns a ```RawProviderResponse``` compatible with ```ArchivedResponseAdapter```. The adapter remains responsible for persisting and verifying the exact response bytes before parsing.

## Reliability policy

- A finite request timeout is passed to the transport.
- Retryable statuses are 408, 429, 500, 502, 503 and 504.
- Other 4xx responses fail immediately; the client never retries authentication or authorization failures.
- Retry count is bounded (1–8 attempts).
- Backoff is exponential and capped. Numeric ```Retry-After``` values are honored but capped by the configured maximum.
- Network timeouts and URL/OS transport failures are retried within the same bound.
- Only GET is supported, avoiding automatic retries of non-idempotent writes.

## Data handling

- Response bytes are not decoded or rewritten.
- Only the HTTP status is copied into archive metadata. Response headers, request headers, URLs, query strings and credentials are not persisted.
- Failure messages exclude URL, headers, response bodies and exception text.
- An empty response is rejected instead of being passed to a parser.
- The injected clock must provide a timezone-aware timestamp.

## Integration

```python
client = RetryingProviderHttpClient(source_id="approved-source")
provider = ProviderTransport(client, url=approved_url, capture_id_factory=...)
adapter = ArchivedResponseAdapter(provider, archive, parser)
```

A small provider-specific wrapper can delegate ```fetch_response()``` to ```client.fetch_response(url, capture_id=...)```. This module does not register, schedule, or activate a provider. It does not decide whether collection, retention, redistribution, model training, or commercial use is permitted.

## Operational limits

This version does not interpret HTTP-date ```Retry-After``` values, expose provider health metrics, or implement a circuit breaker. Those require provider-specific operational policy and are not silently inferred here. The transport's retry behavior is unit-testable through injected transport and sleeper dependencies; no live provider request is part of tests.
