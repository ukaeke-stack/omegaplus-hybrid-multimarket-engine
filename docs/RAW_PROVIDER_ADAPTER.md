# Archive-first provider adapter contract

## Purpose

This bridge joins the raw response archive to the existing historical adapter
contract. Provider transport returns the exact response body and provenance;
the bridge archives and verifies those bytes before invoking the parser.
The resulting adapter can be passed to the existing controlled import
pipeline, which still enforces source registration, acquisition permission,
record quality, and canonical snapshot verification.

## Contract

A transport implements RawResponseProvider.fetch_response() and returns a
RawProviderResponse containing a unique capture ID, original response bytes,
content type, timezone-aware retrieval timestamp, and optional non-secret
metadata.

A parser receives the original bytes and content type and returns canonical
MatchRecord values whose source matches the registered source ID.

## Ordering guarantee

1. Fetch response bytes.
2. Persist the raw body and immutable capture manifest.
3. Verify SHA-256, byte length, and capture identity.
4. Invoke the parser.
5. Validate record source provenance.
6. Let the controlled import pipeline audit and publish canonical snapshots.

A parser failure leaves the original raw response archived for diagnosis and
reprocessing. If archive storage or verification fails, parsing does not run.

## Use with controlled import

    adapter = ArchivedResponseAdapter(
        provider=provider_transport,
        archive=RawResponseArchive("var/raw-provider-responses"),
        parser=parse_provider_payload,
    )
    artifacts = import_registered_source(
        adapter,
        registry_path="config/data-sources.json",
        output_dir="var/normalized/provider-run",
    )

The provider transport is injected; this module adds no HTTP client and
activates no provider. Source registry permissions and provider terms remain
independent gates. Never put credentials, authorization headers, signed URLs,
or personal data in response metadata.
