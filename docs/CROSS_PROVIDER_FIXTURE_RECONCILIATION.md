# Cross-provider fixture reconciliation

The reconciliation function compares provider records using reviewed team and
optional competition identity crosswalks, season, UTC match date, kickoff
tolerance and full-time score. Provider event IDs are not assumed globally
stable.

Pass `competition_crosswalk` to resolve provider-specific competition names
to one canonical competition ID. If omitted, the legacy exact
`competition_id` comparison remains active. Team identity crosswalks are
always required. Season labels still require exact shared values.

Possible outcomes:

- `matched`: unique identity, compatible known kickoff and identical full-time score.
- `ambiguous`: multiple canonical fixtures meet the identity criteria.
- `unresolved_competition_identity`: competition name has no reviewed alias.
- `unresolved_team_identity`: one or both team names have no reviewed alias.
- `home_away_conflict`: the same teams appear only in reversed home/away order.
- `kickoff_conflict`: identity is unique, but both known kickoff timestamps
  differ by more than the configured tolerance.
- `result_conflict`: fixture identity is unique but full-time scores disagree.
- `unmatched`: no canonical fixture meets the required identity criteria.

## Example

```python
from omegaplus_engine.data.competition_identity import CompetitionIdentityCrosswalk
from omegaplus_engine.data.fixture_reconciliation import reconcile_provider_fixtures
from omegaplus_engine.data.schema_v2 import read_v2_snapshot
from omegaplus_engine.data.team_identity import TeamIdentityCrosswalk

teams = TeamIdentityCrosswalk.from_csv("data/team-aliases.csv")
competitions = CompetitionIdentityCrosswalk.from_csv("data/competition-aliases.csv")
report = reconcile_provider_fixtures(
    read_v2_snapshot("data/canonical.csv"),
    read_v2_snapshot("data/provider-export.csv"),
    provider="provider-a",
    canonical_provider="canonical",
    crosswalk=teams,
    competition_crosswalk=competitions,
)
for item in report:
    print(item)
```

A date-only source can be matched on its recorded UTC calendar date but cannot
validate kickoff time. A result conflict is an audit finding, not permission
to overwrite either score; preserve both source records and investigate
correction history. The algorithm does not fuzzy-match teams or competitions,
infer season equivalence, auto-correct reversed fixtures, or merge records.
Review every non-matched status. A `matched` result is a structural
reconciliation candidate, not proof that source data is true.

No live provider dataset or production alias registries are included.
Competition and season mappings require independent review before use.
