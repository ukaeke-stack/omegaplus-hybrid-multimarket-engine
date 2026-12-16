# Append-only match observations

The observation store records source-attributed fixture and result observations
as immutable rows. A provider correction is appended as a new observation; the
previous value remains available in history.

Each row records:
- source identifier and provider's external match identifier;
- observation type (`fixture` or `result`);
- UTC observation timestamp;
- caller-supplied idempotency key;
- canonical JSON payload and SHA-256 digest.

Repeated delivery with the same idempotency key and identical content returns
the existing row. Reusing a key for different content is rejected. Database
triggers reject UPDATE and DELETE operations.

## Important semantics

This store does not decide which provider is authoritative, reconcile
conflicting sources, verify a final score, or establish when a result became
publicly available. Those decisions require source policy and independent
evidence. In particular, `latest` means latest observation from that one
source, not globally verified truth.

The store does not itself enforce source registry permissions. The ingestion
worker or its caller must check registration and acquisition permission before
appending. It does not grant model-training or commercial-use approval.

Use provider-native stable match identifiers. Do not assume IDs from different
providers identify the same match without an explicit crosswalk. Preserve the
original payload semantics and include status/verification fields in the
payload where the provider supplies them.
