# Fixture/market coverage CLI

The `omegaplus-audit-fixture-market-coverage` command runs the explicit expected-vs-observed audit. It requires two JSON inputs: a reviewed expected fixture inventory and provider observations. The inventory must be independently sourced; it must not be generated from the dataset under audit.

## Example

```bash
omegaplus-audit-fixture-market-coverage --inventory data/expected-fixtures.json --observations data/provider-observations.json --markets 1x2 over_under_2_5 btts corners cards --output reports/fixture-market-coverage.json
```

Inventory JSON is an array of objects with exactly `competition_id`, `season_id`, and `fixture_ids` (an array of canonical fixture IDs).

Observation JSON is an array with `source_id`, `competition_id`, `season_id`, `provider_fixture_id`, `canonical_fixture_id`, and boolean `has_final_result`. Optional fields are `available_markets` (array of strings), `identity_resolved` (boolean, default true), and `conflict_flag` (boolean, default false). For unresolved identities, set `canonical_fixture_id` to null and `identity_resolved` to false.

The CLI rejects malformed records and writes no report on input validation failure. A successful audit reports coverage only; it does not establish source authority, data accuracy, legal rights, or completeness beyond the supplied reviewed inventory.