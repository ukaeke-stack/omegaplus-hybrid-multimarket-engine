# Score-based market settlement adapters

This module derives a standard win/loss winning selection from an independently
verified match score and an exact bookmaker quote snapshot.

## Supported market contracts

- `match_winner`: `home`, `draw`, `away`.
- `double_chance`: `home_or_draw`, `home_or_away`, `draw_or_away`.
- `over_under_goals`: `over`, `under`; half-goal lines only.
- `both_teams_to_score`: `yes`, `no`; no line.
- `correct_score`: explicit `home-away` score selections plus a mandatory `other` bucket for every unlisted score.
- Periods: `full_time` and `first_half`, settled from separate score fields.

Team-total markets are settled as independent books: `home_team_total_goals` and `away_team_total_goals` each
require their own exact two-selection (`over` / `under`) quote snapshot and half-goal line.
The combined `team_total_goals` four-selection representation is rejected.
Asian handicap, draw-no-bet, integer totals, corners, cards, half-time result
variants beyond first-half score, and other payout structures are not supported here.

Only standard win/loss settlement is emitted. Push, void, dead-heat, and split
Asian payouts require their own settlement contracts. A score record's source
and record ID are carried through; this module does not independently verify
the provider or infer that a result feed is authoritative.
