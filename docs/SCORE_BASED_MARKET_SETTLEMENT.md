# Score-based market settlement adapters

This module derives a standard win/loss winning selection from a caller-supplied
match score and an exact bookmaker quote snapshot. The caller must authenticate
the result through the trusted provider-verification pipeline before settlement;
this adapter carries provenance fields but does not verify signatures or establish
provider authority.

## Supported market contracts

- `match_winner`: `home`, `draw`, `away`.
- `double_chance`: `home_or_draw`, `home_or_away`, `draw_or_away`.
- `over_under_goals`: `over`, `under`; half-goal lines only.
- `both_teams_to_score`: `yes`, `no`; no line.
- `correct_score`: explicit `home-away` score selections plus a mandatory `other` bucket for every unlisted score.
- Periods: `full_time` and `first_half`, settled from separate score fields.

Team-total markets are intentionally not collapsed into one four-outcome market:
home and away team totals are separate two-way books and need separate quote
snapshot identities. Asian handicap, draw-no-bet, integer totals, corners,
cards, half-time result variants beyond first-half score, and other payout
structures are not supported here.

Only standard win/loss settlement is emitted. Push, void, dead-heat, and split
Asian payouts require their own settlement contracts. A score record's source
and record ID are carried through; this module does not independently verify
the provider or infer that a result feed is authoritative.
