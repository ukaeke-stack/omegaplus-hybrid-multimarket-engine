# Historical season identity crosswalk

Season labels are provider-specific and cannot safely be normalized by
guessing from their text. This registry maps a provider's label to a canonical
season ID, scoped to a canonical competition and bounded by reviewed dates.

## CSV schema

Exact header:

`provider,canonical_competition_id,alias,canonical_season_id,canonical_label,start_date,end_date`

Example:

```csv
provider,canonical_competition_id,alias,canonical_season_id,canonical_label,start_date,end_date
provider-a,eng-1,2024/25,eng-1:2024-25,2024-25,2024-08-01,2025-06-30
provider-b,eng-1,2024-2025,eng-1:2024-25,2024-25,2024-08-01,2025-06-30
```

The date window is inclusive and must be sourced from the competition's
official season calendar or another reviewed source. It is not inferred from
the label. Aliases are normalized for Unicode compatibility, case,
punctuation and whitespace. Unknown labels and dates outside the reviewed
window are rejected. No fuzzy matching or automatic season-boundary
calculation is performed.

## Python

```python
from datetime import date
from omegaplus_engine.data.season_identity import SeasonIdentityCrosswalk

seasons = SeasonIdentityCrosswalk.from_csv("data/season-aliases.csv")
resolution = seasons.resolve(
    "provider-a", "eng-1", "2024/25", date(2024, 9, 14)
)
if resolution.status != "matched":
    # Quarantine the row for reviewed mapping.
    ...
```

A canonical season is competition-specific. Identical labels across leagues
do not imply identical date windows. Postponed fixtures outside a nominal
season window require a reviewed exception or an explicitly revised
calendar; do not silently widen the date range. No production season alias
registry is bundled.
