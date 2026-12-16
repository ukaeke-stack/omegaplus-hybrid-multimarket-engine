# Match Centre fixture source adapter

## Status

The Match Centre consumes a canonical fixture contract, but this branch does not include a live fixture provider. The UI intentionally renders an empty state until an approved adapter is connected. The old illustrative fixture array is not imported into this Match Centre.

## Browser adapter contract

The workspace reads a synchronous adapter from:

```js
window.OmegaMatchCentreFixtureSource = {
  name: "Approved provider adapter",
  list() {
    return canonicalFixtureRecords;
  }
};
```

`list()` must return an array of canonical records. The adapter is responsible for retrieving and normalizing provider data; the Match Centre validates every record before display. Do not mark a record verified merely because it passes schema validation.

## Canonical fixture record

```json
{
  "fixture_id": "stable-canonical-id",
  "kickoff_utc": "2026-12-16T15:30:00Z",
  "status": "scheduled",
  "season": "2026/27",
  "competition": {
    "id": "canonical-competition-id",
    "name": "Competition name",
    "country": "Country"
  },
  "home_team": {
    "id": "canonical-home-team-id",
    "name": "Home team"
  },
  "away_team": {
    "id": "canonical-away-team-id",
    "name": "Away team"
  },
  "source": {
    "provider": "provider-or-official-source",
    "record_id": "provider-fixture-id",
    "fingerprint": "source-record-or-file-fingerprint",
    "retrieved_at_utc": "2026-12-16T15:00:00Z"
  },
  "verified": false
}
```

For `completed` records, also provide non-negative integer `home_goals` and `away_goals`. Scores on scheduled, live, postponed, cancelled or abandoned records are optional and must not be represented as final results unless the source explicitly confirms that state.

## Validation and display rules

- Kickoff and retrieval timestamps must include an explicit timezone; the canonical value is UTC.
- Competition and team IDs are required. Duplicate fixture IDs and duplicate competition/kickoff/home/away identities invalidate all colliding rows.
- Status is one of scheduled, live, completed, postponed, cancelled or abandoned.
- Provider verification remains a separate boolean; schema validity never upgrades an unverified record.
- Source records older than six hours are stale by default and excluded from the interactive list. The validator accepts a configurable freshness window for controlled tests or future provider-specific policy.
- Retrieval timestamps in the future are rejected.
- Display date and kickoff are converted from UTC to `Africa/Lagos` (WAT). Filtering uses the Nigeria calendar date, not the browser's local timezone.
- Only source-backed metadata is shown in the Match Centre detail panel. Form, head-to-head, lineups, event statistics, player metrics and projections require separate contracts and sources.
- A provider outage, malformed response or missing adapter must produce an unavailable state, never sample fallback fixtures.

## Integration gates still open

1. Select and approve an actual fixture provider and document coverage, licensing and reliability.
2. Implement its server-side adapter with retries, rate limits, authentication and provider-specific status mapping.
3. Persist canonical records with correction history and provenance; do not rely on a browser-global adapter for production data.
4. Add identity reconciliation and source-conflict review before a record can be marked verified.
5. Add contract tests against real provider responses with secrets removed.
6. Connect independent services for lineups, match events, historical results and statistics before showing those sections as available.
