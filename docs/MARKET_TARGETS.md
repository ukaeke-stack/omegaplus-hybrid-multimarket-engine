# Canonical full-time market targets

The canonical dataset derives supervised labels from verified final scores.

Supported families:
- Full-time 1X2.
- Three independent double-chance targets: 1X, 12 and X2.
- Both teams to score.
- Correct score and odd/even total goals.
- Match totals over/under 0.5, 1.5, 2.5, 3.5 and 4.5.
- Home and away team totals over/under 0.5, 1.5 and 2.5.

Double-chance markets are independent binary targets. They must not be encoded
as one mutually exclusive class: on a draw, both 1X and X2 win, while 12 loses.
Over/under comparisons use strict greater-than / less-than semantics. All
supported lines are half-goal lines, so no push state exists.

Labels are outcomes only and must never be included as pre-match input features.
Half-time, corners, cards and player props require suitable separate source
data. These target definitions do not establish that models have been trained,
calibrated or validated. That requires licensed historical data, chronological
splits and genuinely out-of-sample evaluation.
