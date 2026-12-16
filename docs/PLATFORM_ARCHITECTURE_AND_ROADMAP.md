# OMEGAPLUS Platform Architecture and Delivery Roadmap

**Status:** Proposed engineering baseline  
**Scope:** The standalone `omegaplus-hybrid-multimarket-engine` repository only.  
**Decision:** Build one central football intelligence platform with multiple clients. Do not turn the project into a mobile-only application or make public data redistribution a prerequisite for the prediction engine.

## 1. Product definition

OMEGAPLUS is a cross-platform football intelligence, prediction, performance-learning and (only after separate authorization) betting-execution system.

Its primary purpose is to produce defensible predictions and improve them through verified outcomes. A global football data service and paid public API are optional future products, not prerequisites for the core engine.

## 2. Logical architecture

1. **Data acquisition and source governance**
   - Provider adapters and controlled operator imports.
   - Source registry, licensing/redistribution permissions, retrieval timestamps and raw-file fingerprints.
   - Fixture, result, team, competition, player, event, lineup, injury and odds records as available and properly licensed.
   - No source is treated as authoritative for every field by default.

2. **Canonical football data platform**
   - Stable match/team/competition identities and provider crosswalks.
   - Immutable raw-source archive plus normalized, versioned records.
   - Deduplication, conflict handling, correction history, coverage and freshness reports.
   - Explicit missing/unknown states; never silently invent or impute critical facts.

3. **Feature and dataset pipeline**
   - Reproducible feature snapshots with a strict pre-kickoff cutoff.
   - Dataset versions, fingerprints, lineage and leakage checks.
   - Chronological splits and walk-forward evaluation; no random split for primary performance claims.

4. **Market-specific prediction services**
   - Shared, governed football features; independent model contracts for each market.
   - Initial order: goal totals, BTTS, match result/double chance, correct score, half-time, corners/cards, then player markets.
   - A market is not functional merely because it appears in the catalogue or UI.
   - No silent cross-market model fallback.

5. **Prediction, settlement and learning ledger**
   - Append-only forecasts with fixture identity, market/line, probability, model/version, dataset and feature fingerprints, cutoff and publication timestamps.
   - Independently verified result settlement and explicit win/loss/void/pending states.
   - Preserve losing predictions and historical model versions.
   - Retraining creates a candidate model; it never overwrites the champion.

6. **Model evaluation and approval**
   - Candidate → research → shadow/prospective → production-approved lifecycle.
   - Market-specific data, leakage, baseline, calibration, uncertainty, stability and prospective evidence gates.
   - Champion/candidate comparisons and rollback capability.
   - Production approval is a per-market decision, not a project-wide switch.

7. **Betting execution (later, separately gated)**
   - Bookmaker integrations only where authorized and technically supported.
   - Odds freshness, price/market/selection identity checks, idempotency, stake limits, exposure limits, balance checks, audit trail and reconciliation.
   - Execution remains disabled until explicit operator authorization and independent safety testing.
   - A forecast is not a bet; an attempted bet is not an accepted bet.

8. **Application and integration layer**
   - Authenticated, versioned APIs with role-based permissions.
   - Responsive web control centre as the primary full-featured interface.
   - Android and iOS clients for mobile workflows.
   - Windows and macOS desktop clients for advanced operations; desktop packaging may initially wrap the web client.
   - Tablet layouts through responsive web/mobile interfaces.
   - Developer API only for explicitly approved/licensed data and services.

## 3. Cross-platform principle

All clients use the same backend services, identity, permissions, prediction ledger and model registry. Do not duplicate model logic in mobile or desktop clients.

Recommended delivery order:
1. Stable backend/API and responsive web control centre.
2. Android and iOS client experience using the same API.
3. Windows/macOS desktop packaging and advanced operator workflows.
4. External developer API and public data products only after licensing, security and operational capacity are established.

The system must remain usable from a phone during development. Advanced training jobs and data processing run on backend/worker infrastructure, not on the user's phone.

## 4. Benchmark and model-approval isolation

A benchmark is an evaluation job, not an application runtime dependency.

- Missing or ineligible benchmark evidence must be reported as `NOT_ELIGIBLE` or `INSUFFICIENT_EVIDENCE`, not as a model failure.
- Benchmark jobs must not block unrelated builds, application startup, API health, data ingestion or research workflows.
- A benchmark may be skipped when its required evidence is absent; the reason and evidence gap must be recorded.
- Skipping a benchmark never counts as passing it.
- Production approval remains blocked for the affected market/model until its required validation evidence exists.
- One market's failed or unavailable benchmark must not block approval of an independently validated market.
- Approval state must be explicit, auditable and fail-closed for production serving and execution.

## 5. Model lifecycle and release rules

| State | Permitted use |
|---|---|
| Development | Coding, experiments and training |
| Research | Clearly labelled research predictions with eligible inputs |
| Shadow / prospective | Timestamped predictions evaluated without execution |
| Production-approved | Production prediction serving for that market |
| Suspended / retired | No new production predictions; retain history |

A model cannot promote itself. Promotion requires a recorded evaluation report, reviewer/approval record, model and dataset fingerprints, defined scope and rollback target. A new model version remains a candidate until it passes the same gates.

## 6. Deployment strategy

Do not wait for every future market and client before deploying any test environment. Do not deploy the current research foundation as a production betting service.

1. Continue backend/data/model development locally and in CI.
2. Deploy an isolated internal QA service when API contracts, secrets, persistent storage, backups and health/monitoring checks are ready.
3. Keep research and production environments and credentials separate.
4. Use persistent storage for the append-only ledger; test restore procedures.
5. Promote individual market capabilities only after their evidence gates pass.
6. Provision paid infrastructure only after the operator explicitly approves recurring costs.

The QA deployment must not depend on a benchmark being eligible and must not imply production model approval.

## 7. Delivery phases and exit criteria

### Phase A — Stabilize the foundation
- Document service boundaries and API contracts.
- Establish data-source governance, canonical identities, data-quality reporting and dataset versioning.
- Ensure benchmark jobs are isolated and model approval is per market.
- Exit: repeatable ingestion and quality reports with traceable provenance; benchmark skips do not break unrelated CI/runtime paths.

### Phase B — Train and validate the first market
- Build reproducible training runs and model artifact registry.
- Train goal models using verified, sufficiently covered historical data.
- Run chronological/walk-forward evaluation, baselines, calibration and leakage audits.
- Exit: independently reviewable evaluation evidence; otherwise remain research-only.

### Phase C — Prospective research and controlled QA deployment
- Timestamp forecasts before kickoff and settle from verified results.
- Track calibration, Brier score, log loss, coverage, drift and market-specific return only when odds/settlement evidence is valid.
- Deploy internal QA with persistent ledger and restore-tested backups.
- Exit: stable service and a meaningful prospective evidence set; no automatic production promotion.

### Phase D — Expand market coverage
- Add one market family at a time with its own data contract, settlement rules, model, evaluation and approval.
- Exit: each market independently satisfies its release gates.

### Phase E — Cross-platform clients
- Complete responsive web operator console.
- Deliver Android/iOS clients and then desktop packaging.
- Exit: shared API, identity, permissions, audit and compatibility tests across clients.

### Phase F — Authorized betting execution
- Implement bookmaker adapter(s), simulation/paper execution, risk controls and reconciliation.
- Exit: separate security, operational, legal/terms and safety approval plus explicit operator authorization. Keep live execution disabled until then.

### Phase G — Optional data products
- Offer public data/API access only for fields with confirmed redistribution rights and sustainable service-level, security and support arrangements.
- This phase is optional and must not delay core prediction capability.

## 8. Non-negotiable engineering principles

- Evidence before claims; no invented fixtures, odds, results, sources or accuracy.
- Preserve raw inputs and immutable prediction history.
- Prevent temporal leakage and silent data corrections.
- Report uncertainty, sample size and coverage alongside performance.
- Keep model development, research serving, production serving and betting execution separate.
- Fail closed for production approval and bet execution; fail soft for optional benchmark jobs.
- One backend and one source of truth for every client.
- No recurring paid infrastructure without explicit approval.
