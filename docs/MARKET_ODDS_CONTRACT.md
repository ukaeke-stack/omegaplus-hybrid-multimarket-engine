# Timestamped market-odds data contract

## Purpose

The engine is multi-market. Odds are time-varying observations, not permanent
attributes of a fixture. Every quote therefore carries its source, bookmaker,
market, selection, period, optional line, quote phase, provider quote timestamp
and local retrieval timestamp.

## Canonical CSV fields

`match_id,source,bookmaker,market,selection,period,line,decimal_odds,quote_phase,quoted_at_utc,retrieved_at_utc`

- `match_id`: canonical fixture key used by the results dataset.
- `source`: provider identifier, not a bookmaker name.
- `bookmaker`: the actual bookmaker whose price was observed.
- `market`: stable market key such as `match_winner_1x2`, `total_goals` or
  `both_teams_to_score`.
- `selection`: stable outcome key such as `home`, `draw`, `away`, `over`,
  `under`, `yes` or `no`.
- `period`: market settlement period, for example `full_time` or
  `first_half`.
- `line`: optional decimal line, e.g. 2.5 goals or -0.5 handicap.
- `decimal_odds`: finite decimal price greater than 1.
- `quote_phase`: `opening`, `snapshot`, `closing` or `in_play`.
- `quoted_at_utc`: provider-supplied time the price applied/was observed.
- `retrieved_at_utc`: time OMEGAPLUS obtained the record.

Both timestamps must include a timezone. Retrieval cannot precede the quote
timestamp. Duplicate observations for the same fixture/provider/bookmaker/
market/selection/period/line/phase/time are rejected.

## As-of selection

`select_quotes_as_of` chooses the latest quote for each bookmaker/market/
selection visible at or before a forecast cutoff. It excludes in-play quotes
by default. A provider's quote timestamp must be independently assessed before
it is trusted as historical public-availability evidence. A bulk-import
retrieval timestamp is not a substitute. If a feed has no defensible quote
timestamp, its records cannot be used for historical as-of odds features.

The selection function does not infer missing bookmaker prices, convert odds
from one market to another, or assume that a quote timestamp is trustworthy.
Closing prices are eligible only if their actual quote time is no later than
the forecast cutoff.

## Implied probability and overround

`implied_probability` returns the raw reciprocal of decimal odds. It does not
remove bookmaker margin. `market_overround` returns the sum of raw implied
probabilities minus one for a single bookmaker market snapshot. The caller
must provide the complete mutually exclusive outcome set; the utility checks
snapshot identity and duplicate selections but cannot infer whether an outcome
was omitted.

## Current status

This is a provider-neutral contract only. No bookmaker odds feed is connected,
no quote dataset has been imported, and no market odds have been used to train
or evaluate a model. A separate licensed feed and documented quote-timestamp
semantics are required before use.
