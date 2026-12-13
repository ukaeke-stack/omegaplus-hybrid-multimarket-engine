# Provider competition identity crosswalk

Competition identifiers and labels are provider-specific. Fixture reconciliation
must not compare unrelated provider IDs as though they shared a namespace.
This registry maps provider-specific competition labels to reviewed internal IDs.

## CSV contract

Use this exact header:

`provider,alias,canonical_competition_id,canonical_name`

Example:

```csv
provider,alias,canonical_competition_id,canonical_name
provider-a,Premier League,eng-1,English Premier League
provider-b,English PL,eng-1,English Premier League
```

Aliases are normalized for Unicode compatibility, case, punctuation and
whitespace. No fuzzy matching, country-based guessing, or name similarity
scoring is performed. Unknown labels remain unresolved. Duplicate and
conflicting normalized aliases for a provider are rejected.

## Python

```python
from omegaplus_engine.data.competition_identity import CompetitionIdentityCrosswalk

registry = CompetitionIdentityCrosswalk.from_csv("data/competition-aliases.csv")
resolution = registry.resolve("provider-a", "Premier League")
if resolution.status != "matched":
    # Quarantine the fixture for reviewed mapping.
    ...
```

A competition alias is not enough to establish season equivalence. Season
labels need their own controlled mapping and review, especially for split
calendar seasons, abbreviated labels, and competitions whose format changed.
No production registry is bundled. Do not create aliases from a fuzzy match
or assume similarly named domestic and continental competitions are equal.
