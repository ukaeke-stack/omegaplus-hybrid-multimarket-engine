# Authenticated result evidence envelope

The result evidence module verifies a timestamped HMAC-SHA256 signature over the exact provider response bytes and binds the verification to the configured source identity, key identifier, payload digest, and verification time.

A valid signature establishes integrity and possession of the configured signing secret; it does not by itself establish that a provider's reported score is correct, complete, or independent of another source. Source allowlists, independence groups, chronology, fixture identity, and consensus checks are separate controls in the settlement pipeline.

The module performs no network requests and does not contain provider credentials. Production signing secrets must be supplied through a secret manager, never committed to source control.
