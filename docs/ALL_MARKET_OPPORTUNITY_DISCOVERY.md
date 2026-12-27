# All-Market Opportunity Discovery and Fixture Search

**Status:** Proposed implementation specification  
**Product:** OMEGAPLUS Hybrid Multi-Market Football Prediction Engine  
**Canonical repository:** ukaeke-stack/omegaplus-hybrid-multimarket-engine  
**Architecture branch:** architecture/next-gen-rebuild

## 1. Objective

Replace fixed-market fixture filtering with a global, fixture-first, all-market opportunity discovery pipeline.

The system must begin with the available football schedule, analyse each eligible fixture, discover the markets and exact lines actually offered by authorized data sources, estimate the probability of each valid selection, compare estimates with timestamped prices, and rank opportunities using separately reported probability, value, uncertainty and evidence quality.

The system must not assume that every match has a good bet, that every market is offered, or that a detailed analysis guarantees the outcome. It must search broadly and abstain honestly when evidence is weak.

This is a multi-market research and forecasting engine. It does not place wagers or conduct financial transactions.

## 2. Core change in search philosophy

Old pattern:
1. Choose one market (for example Over 2.5).
2. Search for fixtures that appear suitable for that market.
3. Reject the slate when too few fixtures qualify.

New pattern:
1. Discover the broadest verifiable upcoming fixture universe.
2. Build a reliable, point-in-time match dossier for each fixture.
3. Discover all supported market offers and their exact selections/lines.
4. Generate market-specific probability distributions.
5. validate, calibrate and compare each probability with fair market prices.
6. Rank each fixture's best supported opportunities and the overall slate.
7. Publish only opportunities that pass the relevant evidence and quality gates.
8. Track every published selection through independent settlement.

The fixture search must not be constrained by a preferred market. Market selection follows fixture evidence, not the reverse.

## 3. Search universe and fixture discovery

### 3.1 Global coverage

Discover senior men's competitions globally, prioritizing major European domestic leagues and cups, international competitions, and other competitions with reliable data. Include African competitions, with Nigerian and West African coverage where verifiable sources provide sufficient depth.

Coverage priority is a search preference, not permission to invent or pad fixtures. Women’s, youth and reserve competitions must be separately identified and included only where the product's scope and data contracts explicitly support them.

### 3.2 Fixture source requirements

For every fixture retain:
- provider and provider fixture ID;
- canonical fixture ID and reviewed provider-to-canonical binding;
- competition, country/region, season and competition tier;
- home/away team identities and venue/neutral status where known;
- timezone-aware kickoff timestamp and source;
- source retrieval timestamp and source event/publication time where available;
- fixture status and last verification time;
- raw response/artifact digest and transformation lineage;
- source usage/retention/training rights status.

Deduplicate provider records using reviewed identity resolution. Conflicting kickoff, team, competition or status evidence enters a discrepancy queue; it must not be silently resolved.

### 3.3 Fixture completeness

Report fixture coverage by source, competition, date and provider. A source returning some fixtures is not evidence that it returned the complete schedule. Do not report a global fixture count as complete without an expected-fixture denominator or a documented coverage basis.

## 4. Match dossier and evidence assessment

Build a point-in-time dossier using only information demonstrably available before the forecast cutoff:
- recent results and opponent-adjusted form;
- home/away performance;
- goals for/against and expected-goals features where independently sourced;
- scoring and conceding distributions;
- head-to-head context only when methodologically justified and not overweighted;
- rest days, travel and fixture congestion where known;
- lineups, absences, injuries and suspensions only from current verifiable sources;
- tactical/event data only when source coverage and rights support it;
- weather/venue context only when reliable and time-stamped;
- competition-specific scoring and home-advantage priors;
- data freshness, completeness, disagreement and out-of-distribution indicators.

Every feature must carry an availability timestamp and provenance. Retrospective facts, post-kickoff data and future result fields are prohibited from pre-match inputs.

A dossier should expose missingness and conflicts, not conceal them behind a single score.

## 5. Dynamic market and offer discovery

Use a versioned market catalogue with market family, outcome classes, line semantics, period, settlement rules, required inputs, supported model, source capability and lifecycle status.

Initial candidate market families:
- match result: home, draw, away;
- double chance and draw-no-bet where offered;
- half-time result and half-time/full-time where supported;
- total goals: over/under at each actual offered line;
- team totals and half-specific totals;
- both teams to score and related variants;
- correct score;
- Asian handicap and European handicap, with exact handicap line;
- corners: totals, team totals and handicaps where supported;
- cards/bookings: totals and team/player markets only where data and settlement rules support them;
- shots and shots on target: totals, team/player lines only where data and settlement rules support them;
- other markets only after explicit data, model, offer and settlement readiness review.

Market names are not sufficient identifiers. Each offer must preserve:
- provider, bookmaker/source and offer ID;
- canonical fixture and market IDs;
- period/segment;
- selection/outcome;
- exact numeric line and line unit where applicable;
- decimal price and quote currency/format;
- quote timestamp, retrieval timestamp and suspension/availability state;
- settlement rule/version and source terms.

Never hardcode a shots, corners, goals or handicap line. Only score exact offers returned by the source. Do not infer that a bookmaker offers a market because another provider lists it.

## 6. Market-specific probability engines

Each market requires a valid target definition, training labels, settlement contract, point-in-time feature set, baseline, probability model, calibration method and evaluation gate.

Examples:
- Goal-count distribution can support 1X2, totals, team totals, BTTS and correct-score probabilities, subject to model validation.
- Handicap probabilities must be computed from the exact line and push/half-win/half-loss settlement semantics.
- Corners models require reliable historical corner counts and compatible line settlement.
- Cards models require comparable card-event definitions and referee/team/player data where used.
- Shots models require consistent shot and shot-on-target definitions, event coverage and player/team identity mapping.

A model for one market does not automatically validate another market. Market coverage is independently gated. If required data is absent, stale, biased or not licensed for the intended use, mark the market unavailable or research-only.

## 7. Probability, price and opportunity evaluation

For every selection, calculate and retain:
- raw model probability;
- calibrated probability and calibration/model version;
- uncertainty interval or uncertainty descriptor;
- benchmark probability;
- timestamped offered odds;
- implied probability;
- market-overround estimate and de-vig method where a complete comparable outcome set exists;
- expected value/expected return under explicit assumptions;
- model disagreement and data-quality flags;
- price freshness and offer availability;
- eligibility decision and reason codes.

Keep these concepts distinct:
1. **Highest probability:** most likely selection, which may have a very short price.
2. **Best value:** selection whose calibrated probability materially exceeds a defensible fair-price benchmark after margin and uncertainty.
3. **Best risk-adjusted opportunity:** selection with an acceptable probability/value/uncertainty profile under a predeclared policy.
4. **Best evidence quality:** selection backed by the most complete, current and independently supported inputs.

Do not rank by confidence alone or treat a high hit-rate market as automatically profitable. Thresholds must be selected on validation data and frozen before final testing. Where the offered price is missing, stale or not executable, report probability research only; do not claim price value.

## 8. Fixture-level and slate-level ranking

For each fixture, return:
- best-supported selection by calibrated probability;
- best value candidate, if any;
- strongest risk-adjusted candidate, if any;
- all other eligible offers with probability and uncertainty;
- abstention status and reason;
- markets not assessed and why.

At slate level, rank by explicit policy dimensions. Do not collapse probability, expected value, confidence and data quality into one opaque score. Provide separate rankings or a transparent composite with documented weights and sensitivity.

A fixture may have no qualifying opportunity. The system must be allowed to return zero selections.

## 9. Accumulator and correlation handling

Accumulator construction is a separate downstream optimization task, not a way to make weak selections appear attractive.

- Calculate the joint probability of the complete combination.
- Do not multiply marginal probabilities unless independence is justified.
- Model within-match market dependence and cross-match dependence where material.
- Remove duplicate or logically incompatible selections.
- Preserve exact odds and offer timestamps for every leg.
- Report joint probability, combined price, expected value and uncertainty.
- Apply maximum-leg and concentration constraints from a versioned policy.
- If correlation cannot be estimated defensibly, disclose the limitation and do not present a precise joint probability as established.

A requested number of legs or combined-odds target never overrides evidence quality. Search widely for candidates, but do not manufacture a qualifying accumulator.

## 10. Prediction ledger, settlement and public performance

Before kickoff, append an immutable record containing:
- prediction ID, canonical fixture ID and verified fixture identity;
- competition and timezone-aware kickoff;
- market, period, selection and exact line;
- quoted odds, provider/bookmaker and quote timestamp;
- raw and calibrated probability, uncertainty and model version;
- feature/data snapshot IDs and prediction publication timestamp;
- decision policy, eligibility reason and source references.

After the event, record independently verified result evidence and settlement state: won, lost, half-won, half-lost, push/void, postponed, abandoned, disputed or unsettled as appropriate to the market rules.

Never overwrite an issued selection. Corrections are append-only revisions with audit history. Publish complete records, including losses and unsettled selections. Performance reporting must include sample size, coverage, odds, ROI methodology and uncertainty; no selective win-only reporting.

## 11. Search and publication workflow

1. Determine the requested WAT date window and search scope.
2. Retrieve fixtures from authorized, rights-screened sources.
3. Reconcile identities, kickoff times and statuses.
4. Build point-in-time match dossiers.
5. Retrieve actual market offers and exact lines.
6. Check source freshness, availability, completeness and settlement compatibility.
7. Run only market models whose data and validation gates permit scoring.
8. Calibrate and compare probabilities with relevant benchmarks and timestamped prices.
9. Rank by probability, value, risk-adjusted quality and evidence quality separately.
10. Apply abstention and accumulator-correlation controls.
11. Re-verify time-sensitive facts immediately before publication.
12. Publish with explicit market, selection, line, odds timestamp, kickoff, probability/uncertainty and evidence caveats.
13. Append the prediction to the ledger and independently settle it after the event.

If current facts cannot be verified, do not publish a match-specific selection. Use evergreen content or skip publication.

## 12. Search output contract

Every run must provide:
- WAT run timestamp and requested fixture window;
- sources queried and source-rights status;
- fixture count by competition/source and known coverage limitations;
- fixture reconciliation conflicts and excluded fixtures;
- number of actual market offers discovered by market family;
- number of offers scored, ineligible and unscored, with reason codes;
- top probability candidates;
- top value candidates;
- top risk-adjusted candidates;
- fixtures with no qualifying opportunity;
- accumulator candidates only when joint risk is defensibly estimated;
- full evidence links, model versions and data cutoffs;
- publication and ledger references.

Do not claim that all markets or all fixtures on the internet were searched. State the actual source universe and coverage.

## 13. Implementation sequence

1. Audit existing fixture discovery, market catalogue, offer/odds schemas, model contracts, evaluation, publication and settlement code. Classify retain/refactor/replace/retire.
2. Define the canonical fixture-search and market-offer contracts.
3. Expand and validate the market catalogue and exact-line semantics.
4. Build provider capability/coverage registry and source freshness/rights gates.
5. Build a fixture-first global search orchestrator with competition coverage reporting.
6. Connect match dossiers to point-in-time feature snapshots.
7. Map each market to validated target/model/settlement contracts; keep unsupported markets gated.
8. Implement separate probability, calibration, fair-price and value projections.
9. Implement fixture/slate ranking with transparent dimensions and abstention.
10. Implement correlation-aware accumulator evaluation.
11. Connect immutable publication and settlement ledgers.
12. Add API/admin visibility for coverage, market readiness, source health, model readiness and performance.
13. Test each increment with deterministic fixtures, contract tests, temporal leakage tests and exact-head CI. Do not merge or deploy unvalidated changes.

## 14. Current known blockers and safeguards

- Historical WFD strict chronological eligibility remains zero because precise kickoff and independently evidenced result-availability timestamps are missing.
- Other archives may improve kickoff and score coverage but do not automatically supply historical point-in-time feature snapshots or result-publication timestamps.
- A source's fixture/odds endpoint availability does not establish data-retention, model-training or commercial-use rights.
- Market-specific data and settlement coverage must be audited before enabling corners, cards, shots, player props or handicaps.
- No model should be described as consistently winning or profitable without prospective, timestamped, complete and independently settled evidence.
- No provider credentials, paid spending, new licence commitments, live wagering or deployment are authorized by this specification.

## 15. Acceptance criteria

The restructuring is complete only when:
- fixture search is not tied to a single market;
- fixtures and exact market offers are independently discoverable and auditable;
- market lines and settlement rules are represented without hardcoding;
- each market has its own readiness and model gates;
- probability, value, uncertainty and evidence quality are distinct outputs;
- abstention is supported and used when appropriate;
- accumulator probability accounts for dependence or clearly withholds unsupported precision;
- every published selection is immutable and independently settleable;
- coverage, omissions, source rights, freshness and blockers are visible;
- tests demonstrate temporal integrity, market/line correctness, settlement correctness and reproducibility.


## 16. Implementation increment — fixture-level evaluation and search orchestration

**Status:** Implemented on the architecture branch; exact-head CI rerun required after a test correction.

Added:
- `src/omegaplus_engine/markets/opportunity.py`: immutable fixture, exact market-offer and selection-forecast snapshots; timezone/chronology checks; exact offer/forecast matching; quote freshness; source authorization; validated-model and calibration gates; binary-settlement-only expected-value calculations; conservative expected value using the lower probability bound; separate probability, value and evidence-quality rankings.
- `src/omegaplus_engine/markets/search.py`: fixture-first orchestration that joins all supplied fixture offers to exact forecast contracts without a preferred market; reports fixture and offer counts, scored/unscored offers, market-family coverage, per-fixture best candidates and separate global rankings.
- `tests/test_market_opportunity.py` and `tests/test_market_search.py`: regression tests for exact line handling, stale prices, chronology, source rights, model/calibration gates, unsupported settlement types, ranking separation, multiple market families, unmatched offers and ambiguous forecasts.

Important v1 boundary:
- The service consumes snapshots supplied by provider adapters; it is not itself a live global fixture or bookmaker feed.
- Binary win/loss settlement is supported for expected-value calculation. Push, half-win, half-loss, void and dead-heat contracts are rejected until a payout-vector contract is implemented.
- Research/un-calibrated model outputs remain inspectable but cannot pass the default publication policy.
- Provider completeness and global schedule coverage are not inferred from the supplied batch.
- The service does not train a model, create odds, place bets or override provider rights.

CI on intermediate commit `036c314e30706c01bc892acb94716019f3a5a5c0` exposed one incorrect test expectation: the test expected a selection with zero point-estimate EV and negative conservative EV to remain eligible under the default policy. The policy correctly rejected it. The test fixture was corrected to use a positive conservative edge, and stricter validation was added for boolean authorization fields, integer quote-age limits and finite EV thresholds. A fresh exact-head CI run is required before treating this increment as tested.
