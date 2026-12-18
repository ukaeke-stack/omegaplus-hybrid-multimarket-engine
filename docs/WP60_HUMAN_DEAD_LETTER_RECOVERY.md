# WP60 — Human-controlled dead-letter retry recovery

## Implemented scope
- A blocked retry can be recovered only through an explicit reviewer action.
- Recovery requires a human reviewer identity, a reason, and one or more evidence references.
- Automated reviewer identities are rejected.
- Recovery applies only to the latest blocked retry for the exact registered evidence URL.
- The current bounded provider approval, live-capture capability assessment, and both fresh evidence checks are revalidated inside a SQLite write transaction.
- The retry attempt count is cumulative and is not reset by recovery. Recovery is refused once the configured attempt ceiling has been reached.
- A new scheduled retry event is appended; the original blocked event is never edited or deleted.
- A separate append-only recovery ledger links the original blocked event to the new retry and records reviewer, rationale, evidence references, and timestamp.
- Recovery schedules work for a future timestamp; it does not dispatch or contact a provider.

## Safety boundaries
Recovery does not grant or renew provider rights, change allowlists, create credentials, poll feeds, activate models, deploy releases, or place wagers. A human recovery decision is not a substitute for provider authorization.

## Validation
Tests cover successful audited recovery, rejection of automated reviewers, preservation of the original blocked event, and refusal after provider approval revocation. The retry ceiling remains cumulative across recovery.
