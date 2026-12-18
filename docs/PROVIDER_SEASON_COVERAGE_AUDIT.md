# Season-level provider coverage audit

The audit consumes a saved provider response (no live HTTP client is invoked). For API-Football, use its documented `/leagues` response, which includes season-specific coverage flags. The provider explicitly warns that coverage varies by season and fixture, and that a true flag does not guarantee data for every match.

## Audit dimensions

- Competition ID/name and country
- Season year
- Fixtures, events, lineups, match/player statistics, standings, players, scorers, injuries, predictions and odds flags
- Evidence checked date
- Fresh/stale/future evidence classification

Unknown fields remain unknown. False remains unsupported. A stale or future-dated snapshot is excluded from the fresh summary.

## Critical limitation

A provider coverage flag is not an observed record count and is not a completeness guarantee. The next stage must compare returned fixtures with official competition schedules and independently reconcile completed match results. Do not infer that a missing statistics flag means the fixture itself is missing.

## API-Football documentation

- Coverage catalogue: https://www.api-football.com/coverage
- Football API documentation: https://www.api-football.com/documentation
- Coverage object and season-level semantics: https://www.api-sports.io/documentation/football/v3

This module makes no network calls, stores no credentials and does not enable a provider. Operators must export a lawful provider response through an approved process before running the audit.
