# Provider team identity crosswalk

Provider team labels are not stable identifiers. The engine therefore resolves
provider names only through an explicit, reviewed alias registry. It does not
silently equate similarly spelled names or infer that two clubs are identical.

## Alias CSV

Use the exact header:

`provider,alias,canonical_team_id,canonical_name`

Each row maps one provider-specific label to one internal team ID. Provider
names are case-insensitive. Alias matching normalizes Unicode compatibility
forms, case, punctuation and repeated whitespace; it does not remove accents,
strip club suffixes, or perform fuzzy matching.

Example:

```csv
provider,alias,canonical_team_id,canonical_name
provider-a,Man Utd,team-0001,Manchester United
provider-b,Manchester United FC,team-0001,Manchester United
```

## Python use

```python
from omegaplus_engine.data.team_identity import TeamIdentityCrosswalk

crosswalk = TeamIdentityCrosswalk.from_csv("data/team-aliases.csv")
resolution = crosswalk.resolve("provider-a", "Man Utd")
if resolution.status != "matched":
    # Keep the source row unresolved; do not guess.
    ...
```

Conflicting normalized aliases for the same provider are rejected at load time.
Unlisted names return `status="unresolved"`. Add aliases only after reviewing
club identity, competition, country and season context. A name match alone is
not proof that a club's legal or sporting identity is unchanged over time.

This component does not reconcile fixtures, infer historical club renames, or
claim that a provider's event ID is canonical. Those remain separate audit
steps. No production alias dataset is bundled.
