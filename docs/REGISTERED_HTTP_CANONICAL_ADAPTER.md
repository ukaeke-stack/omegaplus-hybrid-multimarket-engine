# Registered HTTP canonical adapter

`RegisteredHttpCanonicalAdapter` composes the source registry, source-specific HTTPS endpoint policy, bounded GET transport, immutable raw archive and a provider-specific strict parser.

## Integration contract

The adapter is callable as `adapter(source: DataSource) -> list[CanonicalMatchV2]`, matching `ingest_registered_source` in `ingestion_coordinator.py`.

```python
adapter = RegisteredHttpCanonicalAdapter(
    source=registered_source,
    endpoint_url="https://api.provider.example/results",
    endpoint_policy=reviewed_endpoint_policy,
    archive=RawResponseArchive("data/raw"),
    parser=parse_provider_payload,
)
report = ingest_registered_source(
    registered_source,
    adapter,
    "data/canonical/provider-batch.csv",
    purpose="research",
)
```

The parser contract is `parser(raw_bytes, content_type, retrieved_at_utc)` and must return a list of `CanonicalMatchV2` records. It must preserve the registered source ID and explicit upstream provenance/licence values. It must not invent kickoff timestamps, competition identifiers, scores, or licence claims.

## Execution order and failure handling

1. Check source acquisition permission.
2. Verify the invocation uses the same registered source identity.
3. Validate the HTTPS URL against the source-specific exact-host allowlist.
4. Perform a bounded GET with retry policy.
5. Store the exact response body in the immutable raw archive.
6. Verify the archive SHA-256 and byte length.
7. Only then call the parser.
8. Reject empty, wrong-type, wrong-source or duplicate-ID batches.
9. Return canonical records to the existing ingestion coordinator, which applies its own purpose gate and immutable snapshot publication checks.

If parsing fails, the raw response remains archived and verified for diagnosis/replay; no canonical snapshot is published by this adapter. Transport failures do not create raw captures because no successful response body exists. Errors remain visible to the caller/worker for ledger failure handling.

## Permissions and scope

Acquisition permission is necessary but not sufficient for research, model training or commercial use. The downstream coordinator must separately check the requested purpose. This adapter does not enable providers, infer data-use rights, or make live requests during construction. Tests use an injected fake transport.
