# Closing-line value (CLV) audit

## Scope
The CLV utility compares a decision-time quote with a closing quote for the
same canonical fixture, source, bookmaker, market, selection, settlement
period, and exact line. It does not compare different bookmakers or handicap /
totals lines. Missing closes are left unmatched; they are never imputed.

## Measures
- `probability_clv`: raw closing implied probability minus raw decision-time
  implied probability. Positive means the market moved toward the selection.
- `odds_clv_pct`: decision decimal odds divided by closing decimal odds,
  minus one. Positive means the decision price was better than the close.

Both are descriptive measures from raw decimal odds. They are not de-vigged,
do not account for bookmaker margin allocation, and are not proof of model
skill or profitability. A complete same-snapshot outcome book is needed for
margin-adjusted probability analysis.

## Data-quality rules
- Decision inputs must be explicitly marked `opening` or `snapshot`.
- Close inputs must be explicitly marked `closing`.
- Exact fixture/bookmaker/market/selection/period/line identity is mandatory.
- The close timestamp cannot precede the decision timestamp.
- Duplicate decision identities and multiple closing records for one identity
  fail closed rather than selecting an arbitrary record.
- Missing close records produce no CLV observation and must be counted by the
  caller when reporting coverage.

The function does not infer that a provider's `closing` label is authentic,
that its timestamp reflects public availability, or that a quote was actually
bettable at the displayed price. Provider semantics and execution evidence
must be audited separately.

## Interpretation
Report sample size, unmatched-close rate, source/bookmaker coverage, and
market/line composition alongside any CLV average or distribution. Do not
aggregate across different market lines as though they were interchangeable.
