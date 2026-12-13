# Cross-provider fixture reconciliation

The reconciliation function compares provider records to a canonical fixture
set using competition ID, season, UTC match date and explicit team identity
aliases. Provider event IDs are not assumed to be globally stable.

Possible outcomes:

- `matched`: exactly one candidate meets the identity criteria.
- `ambiguous`: multiple canonical fixtures meet those criteria.
- `unresolved_team_identity`: one or both provider names have no reviewed alias.
- `home_away_conflict`: the same teams appear only in reversed home/away order.
- `kickoff_conflict`: identity is otherwise unique, but both known kickoff
  timestamps differ by more than the configured tolerance.
- `unmatched`: no candidate meets the required identity criteria.

## Example

```python
from omegaplus_engine.data.fixture_reconciliation import reconcile_provider_fixtures
from omegaplus_engine.data.schema_v2 import read_v2_snapshot
from omegaplus_engine.data.team_identity import TeamIdentityCrosswalk

crosswalk = TeamIdentityCrosswalk.from_csv("data/team-aliases.csv")
report = reconcile_provider_fixtures(
    read_v2_snapshot("data/canonical.csv"),
    read_v2_snapshot("data/provider-export.csv"),
    provider="provider-a",
    canonical_provider="canonical",
    crosswalk=crosswalk,
)
for item in report:
    print(item)
```

A date-only source can be matched on its recorded UTC calendar date but cannot
validate kickoff time. The algorithm does not fuzzy-match teams, infer
competition equivalence, auto-correct reversed fixtures, or merge records.
Review every non-matched status and retain source rows and provenance. A
`matched` result is a structural reconciliation candidate, not proof that
the source data is true or that scores agree.

The current function assumes competition IDs and season labels already share
a common controlled vocabulary. Cross-provider competition reconciliation is
a separate unresolved requirement. No live provider data or production
crosswalk is included.
