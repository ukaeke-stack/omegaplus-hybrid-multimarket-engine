# Multimarket catalogue and release gates

The engine uses one central market catalogue. Each market has its own target definition, settlement basis, specialist model and evaluation record. Catalogue entries are inventory/discovery candidates, not evidence that a provider feed, historical dataset or trained model exists.

## Catalogue

| Market family | Catalogue identifiers | Current state |
|---|---|---|
| Total goals | `over_0_5`, `over_1_5`, `over_2_5`, `over_3_5`, `over_4_5` | Over 2.5 is research-only; other lines planned |
| Match result | `match_result_1x2`, `double_chance`, `draw_no_bet` | Planned |
| Team goals | `both_teams_to_score`, `home_team_over_0_5`, `away_team_over_0_5` | Planned |
| Half-time | `half_time_result`, `half_time_full_time` | Planned |
| Corners/cards | `total_corners_9_5`, `total_cards_4_5` | Planned; separate source governance required |
| Shots | `total_shots_over_under`, `total_shots_on_target_over_under`, `home_team_shots_over_under`, `away_team_shots_over_under`, `home_team_shots_on_target_over_under`, `away_team_shots_on_target_over_under`, `home_team_shots_first_half_over_under`, `away_team_shots_first_half_over_under`, `home_team_shots_second_half_over_under`, `away_team_shots_second_half_over_under` | Dormant discovery candidates; no model, data feed or prediction activation |
| Scoreline/handicap | `correct_score`, `asian_handicap` | Planned; line/score-specific contracts required |

## Total-shots discovery boundary

The shots entries are deliberately catalogue-only additions inside the existing engine; they do not create a separate service, worker, schedule, model-training job or deployment target. They may be considered by future market-discovery evaluation when the existing discovery pipeline has capacity.

- The bookmaker's numeric line is discovered as an offer-level field; the engine does not enumerate a fixed list of thresholds. Any provider-supplied numeric line can be represented. Numeric formatting variants such as `20.50` and `20.5` normalize to the same contract; genuinely different lines remain distinct evaluation contracts.
- The runtime discovery primitive groups offers by event scope, market family, selection schema, line, period and settlement rules. Provider adapters supply the offers; discovery does not itself connect to or scrape bookmakers. Provider authorization and evidence gates still apply.
- The existing scheduled discovery service can poll injected, explicitly allowlisted adapters, persist discovered contracts and hand eligible candidates to an injected training/evaluation dispatcher. This handoff is not model approval, production deployment or permission to publish forecasts; catalogue status and the full market-specific release gates remain controlling.
- Team-specific full-match shots and shots-on-target contracts are split by home/away side.
- Half-specific team-shot contracts are split by home/away side and first/second half; first-half stoppage time belongs to the first half. The catalogue does not infer or merge a bookmaker's differently named period market.
- The source's definition of a shot must be documented and consistent across historical and prospective data.
- Shots-on-target rules require explicit reconciliation for blocked attempts, woodwork, goalkeeper saves and provider corrections.
- Candidate discovery must record source identity, publisher group, licensing/access basis, competition coverage, timestamps, missingness and correction history.
- Insufficient or incomparable data leaves the candidate rejected/ineligible. No fallback to goals, possession or another proxy is allowed.
- These entries remain `planned`: they cannot emit predictions, enter user-facing pick lists, or affect the existing Over 2.5 workflow.

The catalogue addition is not a claim that autonomous discovery polling or discovery-to-training orchestration is already implemented. Those integrations remain separate existing work.

## Probability contracts

- Binary markets must emit both outcomes and probabilities summing to one.
- Categorical markets must emit every declared mutually exclusive outcome and sum to one.
- Event-set outputs may expose individually valid event probabilities without forcing them to sum to one; this is not a substitute for a complete scoreline distribution.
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
