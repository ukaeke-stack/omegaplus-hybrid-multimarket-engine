# Score-based market settlement adapters

This module derives a standard win/loss winning selection from an independently
verified match score and an exact bookmaker quote snapshot.

## Supported market contracts

- `match_result_1x2`: `home`, `draw`, `away`; full-time only.
- `half_time_result`: `home`, `draw`, `away`; first-half period only.
- `double_chance`: `home_or_draw`, `home_or_away`, `draw_or_away`; full-time only.
- `over_0_5` through `over_4_5`: `over`, `under`; each market ID is bound to its matching half-goal line.
- `both_teams_to_score`: `yes`, `no`; full-time only, no line.
- `correct_score`: explicit `home-away` score selections plus a mandatory `other` bucket; full-time only.

Team-total markets use the catalogue's line-specific IDs: `home_team_over_0_5`,
`home_team_over_1_5`, `home_team_over_2_5`, and their `away_team_...` counterparts.
Each ID requires its own exact two-selection (`over` / `under`) quote snapshot, and
the quote line must match the ID. Generic team-total IDs and the combined
`team_total_goals` four-selection representation are rejected.
Asian handicap, draw-no-bet, integer totals, corners, cards, half-time result
variants beyond first-half score, and other payout structures are not supported here.

Only standard win/loss settlement is emitted. Push, void, dead-heat, and split
Asian payouts require their own settlement contracts. A score record's source
and record ID are carried through; this module does not independently verify
the provider or infer that a result feed is authoritative.
