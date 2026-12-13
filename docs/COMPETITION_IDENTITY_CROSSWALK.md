# Competition identity crosswalk

## Purpose

Provider competition labels are not stable identifiers. This component maps
explicit provider-specific labels to canonical competition IDs without fuzzy
matching. Country is included in the lookup key to prevent a label such as
"Premier League" from colliding across countries.

## CSV schema

The header must be exactly:

`provider,alias,country,canonical_competition_id,canonical_name`

Each row is a reviewed mapping. For example:

```csv
provider,alias,country,canonical_competition_id,canonical_name
provider_a,Premier League,England,eng-premier-league,English Premier League
provider_b,English PL,England,eng-premier-league,English Premier League
provider_a,Premier League,Nigeria,nga-premier-league,Nigeria Premier League
```

The example IDs are illustrative, not a production registry.

## Resolution rules

- Provider, country and competition alias must all match after conservative
  Unicode compatibility, case, punctuation and whitespace normalization.
- No fuzzy, substring, geographic inference or name similarity matching.
- Unknown aliases return `unresolved`; no canonical ID is fabricated.
- Duplicate alias keys are rejected. Conflicting targets are rejected.
- Season is not part of competition identity. Season compatibility remains a
  separate fixture-level check.
- Country values must use a controlled vocabulary in production. This module
  normalizes spelling typography but does not infer country equivalence
  (for example, "USA" versus "United States").

## Current limitations

This is a crosswalk mechanism, not a populated registry. No production provider
aliases have been supplied or verified. Fixture reconciliation does not yet
consume this crosswalk; integration must be a separate change with explicit
tests for unresolved, ambiguous and conflicting competition identities.
