# Prediction record ledger — storage boundary

## Current implementation
- Publication and settlement are separate append-only event types.
- Publication requires timestamped evidence and a confidence value in the 0–100 range.
- Settlement requires an existing publication, a non-negative final score, a supported outcome and timestamped evidence.
- Over 2.5 selections are settled against the recorded full-time score: three or more total goals is a win; fewer than three is a loss. A contradictory outcome is rejected (void remains a separately evidenced exception).
- Tips & Results reads the local ledger and displays publication/settlement evidence, model version and correction linkage while explicitly labelling the data as browser-local and non-authoritative.
- The Performance tab calculates local accuracy from unique settled selections (wins divided by wins plus losses); void outcomes are excluded. It labels this metric as local-only and does not calculate ROI without odds and stake records.
- Corrupt or unsupported local ledger data is shown as unavailable; the interface does not silently present it as an empty ledger.
- Corrections must identify the latest settlement and provide a correction reason; earlier events remain in the event history.
- Stored event streams are validated in order: each settlement must follow its publication, match its fixture ID, and either be the first settlement or supersede the immediately preceding settlement with a non-empty correction reason. Invalid or tampered chains fail closed.
- The repository supports an in-memory adapter and an injected versioned storage adapter. The storage adapter validates its envelope, rejects duplicate event IDs and fails closed on malformed or unsupported stored data.

## Browser persistence limitation
The injected storage adapter is only a client-side persistence seam. If backed by browser localStorage, it is local to one browser profile/device, can be cleared or edited by the user, and does not provide transactional multi-writer safety, server authorization, backups or tamper resistance. It must not be represented as the permanent authoritative prediction ledger.

## Production requirements before authoritative use
- Server-side database with append-only permissions and transactionally enforced unique event IDs.
- Authenticated account/engine scope enforced on every read and write by the server.
- Idempotency keys for publication and settlement requests.
- Immutable evidence snapshots with source identity, retrieval time and content fingerprint.
- Audited correction workflow; correction events must supersede only the current settlement.
- Backups, restore tests, retention policy, monitoring and security review.
- UI must distinguish local draft/history from server-confirmed records.

No live prediction provider, betting endpoint or autonomous wagering capability is enabled by this module.
