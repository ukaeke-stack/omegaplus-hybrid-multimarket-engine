# Multimarket catalogue and release gates

The engine is not an Over 2.5-only product. It has a central, explicit market catalogue so every market can have its own target definition, settlement basis, specialist model, and evaluation record.

## Catalogue

| Market family | Catalogue identifiers | Current state |
|---|---|---|
| Total goals | `over_0_5`, `over_1_5`, `over_2_5`, `over_3_5`, `over_4_5` | Over 2.5 is research-only; other lines planned |
| Match result | `match_result_1x2`, `double_chance`, `draw_no_bet` | Planned |
| Team goals | `both_teams_to_score`, `home_team_over_0_5`, `away_team_over_0_5` | Planned |
| Half-time | `half_time_result`, `half_time_full_time` | Planned |
| Corners/cards | `total_corners_9_5`, `total_cards_4_5` | Planned; separate source governance required |
| Scoreline/handicap | `correct_score`, `asian_handicap` | Planned; line/score-specific contracts required |

The catalogue is an inventory, not a claim that these markets already have trained or validated models. Additional lines (including alternate totals, team totals, corners, cards, handicaps and player markets) should be added as distinct contracts rather than being silently treated as equivalent.

## Probability contracts

- Binary markets must emit both outcomes and probabilities summing to one.
- Categorical markets must emit every declared mutually exclusive outcome and sum to one.
- Event-set outputs may expose individually valid, potentially overlapping event probabilities without forcing them to sum to one.
- Correct score is a categorical distribution over exact scorelines 0-0 through 4-4 plus an exhaustive `other` bucket for every scoreline outside that grid. The bucket must be retained so the declared outcomes remain mutually exclusive and exhaustive.
- Every prediction records the model/version, dataset fingerprint, feature version, generation timestamp and fit cutoff.
- Requests and predictions require timezone-aware timestamps.

## Model routing and release gates

Each market must have its own specialist model registration. The router does not fall back to another market's model. A planned market cannot emit a prediction. Research markets require an explicit opt-in and must not be presented as live-ready.

Before a market can move beyond research, it needs:
1. A precise settlement definition and independently governed data source(s).
2. Adequate historical coverage with provenance, identity reconciliation and correction history.
3. Leakage-safe chronological and walk-forward evaluation.
4. Baseline comparison, calibration, uncertainty and competition/season stress tests.
5. Prospective pre-kickoff tracking with immutable predictions and settled outcomes.

No market status changes automatically because code or unit tests pass. No historical dataset or model performance is implied by this catalogue.
