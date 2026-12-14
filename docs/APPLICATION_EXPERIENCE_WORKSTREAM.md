# Application Experience Workstream

**Status:** Planned — design and product-contract work may proceed in parallel with engine research.  
**Implementation dependency:** Production prediction screens and live recommendations remain gated by stable serving contracts and market release gates.

## Objective

Design a clear web and mobile application around the OMEGAPLUS Hybrid Multimarket Engine. The application must let a user discover fixtures, select matches and markets, request analysis, understand the evidence and uncertainty, save selections, and review historical performance without duplicating prediction logic in the client.

This workstream is part of the same standalone OMEGAPLUS product. It must not connect to or share databases, credentials, model artefacts, or deployment environments with existing OMEGAPLUS applications.

## Product principles

1. **Engine is authoritative.** The frontend never calculates, adjusts, or fabricates probabilities, confidence, odds, expected value, settlement, or results.
2. **Evidence before persuasion.** Distinguish verified facts, model outputs, market prices, estimates, missing data, and unavailable information.
3. **No false readiness.** A research-only or planned market is labelled as such and cannot be presented as a live-ready recommendation.
4. **User control.** Users choose dates, competitions, fixtures, markets, filters, and whether to save or combine selections.
5. **Explainability.** Every prediction can expose its timestamp, model/version, data coverage, evaluation status, probability, uncertainty, and reasons for abstention.
6. **Mobile-first, web-capable.** Navigation and match selection must work on a small Android screen and scale to desktop.
7. **Accessible and resilient.** Clear loading, empty, error, stale-data, offline, and retry states; readable contrast and touch targets.

## Information architecture

Primary navigation:

- **Home** — today's overview, saved items, recent analyses, engine/service status.
- **Fixtures** — date selector, country/competition filters, search, kickoff time, fixture status.
- **Prediction Centre** — selected fixture, available market catalogue, market-specific forecast and evidence.
- **Multi-Match Builder** — user-selected fixtures and eligible markets; show combined calculations only when supported by the server contract and explicitly label correlation limitations.
- **Command Centre** — natural-language request entry plus suggested commands and request history.
- **Research Reports** — separate OMEGAPLUS daily board, Daily Deep Football Picks, and Correct-Score Research outputs; preserve each report's distinct rules and provenance.
- **Performance Centre** — settled prediction history, sample sizes, calibration, market breakdown, time windows, and transparent exclusions.
- **Strategy Lab** — controlled strategy experiments and comparisons; no autonomous production changes.
- **Settings** — timezone, display preferences, notifications, privacy, account and security.

On narrow screens, use a compact bottom navigation for Home, Fixtures, Predictions, Commands, and More. Secondary destinations live under More. On wide screens, use a persistent sidebar.

## Core user journeys

### 1. Find and select matches

1. Open Fixtures.
2. Select a date (default to the user's configured timezone; store and exchange timestamps in UTC).
3. Filter by country, competition, kickoff window, and fixture status.
4. Search by team or competition.
5. Select one fixture or add several fixtures to a temporary selection tray.
6. Open a fixture to inspect kickoff, competition, teams, source freshness, and available markets.

Fixture cards must show postponed, cancelled, live, completed, and unverified statuses distinctly. Do not offer a pre-match request for a fixture that is already live or completed. Never invent fixtures or silently substitute another match.

### 2. Request a prediction

1. Open a fixture.
2. Choose only markets that the API says are available for that fixture and user permission.
3. Show each market's readiness state: planned, research-only, prospective-tracking, or approved for serving.
4. Submit the request.
5. Display the returned forecast exactly as supplied by the engine, including abstentions and warnings.
6. Open the evidence panel for model/version, forecast timestamp, data coverage, evaluation summary, probability and uncertainty, and known limitations.

Do not show a confidence percentage unless the API defines its meaning and supplies the value. Do not convert probability into a guarantee or imply that a high probability means a safe bet.

### 3. Use the Command Centre

The command interface accepts a natural-language request but resolves it into a visible, reviewable structured request before execution. Examples:

- “Show today's fixtures in the Premier League.”
- “Find available Over 2.5 research forecasts for this evening.”
- “Analyse this selected match across all currently available markets.”
- “Compare the available BTTS and total-goals forecasts for these matches.”
- “Show my settled predictions from last week.”

The confirmation preview should show parsed date/timezone, competition, fixture IDs, requested markets, filters, and any unsupported or unavailable parts. Ask for clarification when a command maps to multiple fixtures or is materially ambiguous. Never interpret a command as permission to place a bet or perform an external financial transaction.

### 4. Build a multi-match selection

Users add and remove fixtures and market selections explicitly. The builder validates that every leg is supported, uses compatible settlement definitions, and has an eligible forecast. The server—not the browser—owns price aggregation, probability calculations, correlation treatment, and any expected-value calculation. If correlation or price data is unavailable, say so and withhold unsupported combined metrics.

### 5. Review performance

Performance views must distinguish predictions issued, predictions eligible for settlement, settled predictions, voids, missing outcomes, and excluded records. Show denominator and sample size beside every rate. Allow filtering by market, model version, competition, and time period. Do not combine separate report products into one accuracy figure unless their inclusion rules are explicit.

## Screen requirements

| Screen | Required content and behaviour |
|---|---|
| Home | Today's fixture count, saved selections, recent requests, service/data freshness and clear status |
| Fixtures | Search, date/timezone, competition filters, status, selectable fixture cards |
| Fixture detail | Verified fixture metadata, available market catalogue, data freshness and request action |
| Prediction detail | Forecast, outcome probabilities, model/version, timestamp, uncertainty, evidence, warnings, abstention |
| Command Centre | Request input, parsed-request preview, confirmation, progress, result and history |
| Multi-Match Builder | Selected fixtures/markets, validation, unsupported-leg reasons, server-calculated outputs only |
| Research Reports | Separate report identities, inclusion rules, timestamps, citations/provenance and results |
| Performance Centre | Settled ledger, denominators, calibration and market/model filters |
| Strategy Lab | Experiment definition, versioned comparisons, approval boundaries and audit trail |
| Settings | Timezone, accessibility, notification, privacy and account controls |

## API and integration contracts

A first proposal is recorded in [API_CONTRACT_V1_DRAFT.md](API_CONTRACT_V1_DRAFT.md). Its machine-readable translation is [openapi/omegaplus-v1.yaml](../openapi/omegaplus-v1.yaml), with validation notes in [API_CONTRACT_AUTOMATION.md](API_CONTRACT_AUTOMATION.md). The OpenAPI document and synthetic consumer/provider schema tests are now committed for review. They do not exercise an HTTP provider: endpoint implementation, authentication provider, persistence, workers, and live prediction service do not exist. Owner approval and real provider integration tests remain outstanding.

Before production frontend integration, define and version contracts for:

- Fixture search/list/detail and fixture status.
- Competition and market catalogue, including market readiness and settlement definitions.
- Forecast request, asynchronous job status, result, abstention, and error response.
- Evidence/provenance and model evaluation metadata.
- User selections and saved items.
- Command parsing preview and confirmed execution.
- Multi-match validation and server-side calculations.
- Prediction ledger, settlement, and performance aggregates.
- Authentication, authorization, rate limits, audit events, and user data export/deletion.

All request/response timestamps must be timezone-aware. The API must identify stale or incomplete data. Idempotency keys are required for retryable forecast/job submissions. Clients must tolerate unknown future enum values and must not infer market availability from a hard-coded list.

## Delivery stages and acceptance criteria

### UX-1 — Product requirements and navigation
- Confirm user roles, core journeys, navigation hierarchy, terminology, and mobile/web breakpoints.
- Produce a screen inventory and text wireframes. Initial screen flows and interaction contracts are documented in [APP_SCREEN_FLOWS.md](APP_SCREEN_FLOWS.md).
- Status: **In progress** — initial text wireframes and shared interaction-state requirements are drafted; product-owner review and terminology confirmation remain open.
- Acceptance: every primary journey above has a documented happy path, empty state, error state, and permission boundary, followed by review and acceptance.

### UX-2 — Visual system and interactive prototype
- Define typography, spacing, colour semantics, accessible status patterns, reusable fixture/market/prediction cards, and responsive layouts.
- Prototype Home, Fixtures, Fixture Detail, Prediction Detail, and Command Centre first.
- Acceptance: clickable prototype supports fixture search/selection and a mocked request preview; mock data is visibly labelled and cannot be mistaken for real forecasts.

### API-1 — Contract alignment
- Status: **In progress — draft OpenAPI 3.0.3 and schema contract tests authored; engineering approval pending.**
- OpenAPI lint/validation and consumer request plus provider response-fixture checks are wired into GitHub Actions.
- The current provider checks validate synthetic payloads against schemas only; they do not claim a running provider.
- Acceptance: contract tests cover supported, planned, research-only, unavailable, stale, and abstaining market states.

### APP-1 — Frontend foundation
- Implement navigation, authentication boundary, design tokens, responsive shell, API client, and accessible component primitives.
- Acceptance: no prediction logic exists in the client; errors/loading/offline states are tested.

### APP-2 — Fixtures and selection
- Implement fixture discovery, filters, details, selection tray, and saved selections.
- Acceptance: fixture identity and status come from the API; timezone conversion is correct; live/completed fixtures cannot be submitted as pre-match.

### APP-3 — Prediction and command workflows
- Implement market availability, forecast requests, command parsing preview, result/evidence display, and request history.
- Acceptance: frontend displays server outputs without mutation and clearly labels model readiness and limitations.

### APP-4 — Builder and performance
- Implement multi-match validation, server-owned calculations, ledger, settlement states, and performance views.
- Acceptance: all aggregate metrics expose denominators, time windows, market/model filters, and exclusions.

### APP-5 — Security, usability and release
- Complete accessibility, mobile-device, security, privacy, load, observability, and end-to-end tests.
- Acceptance: release checklist is signed off; no critical/high unresolved defects; production integration is enabled only for markets that have passed the engine's applicable gates.

## Dependencies and non-goals

- UX discovery, information architecture, wireframes, and prototype can start now in parallel with backend work.
- Live forecast integration depends on stable API contracts, operational readiness, and applicable market release approval.
- The interface does not train models, create independent predictions, alter model outputs, place bets, or bypass human approval controls.
- A visual prototype is not evidence that backend capabilities exist.
- No real bookmaker account, wallet, payment, or bet-placement integration is included in this workstream.

## Progress tracking

| Stage | Status | Evidence / remaining gate |
|---|---|---|
| UX-1 Product requirements and navigation | In progress | `APP_SCREEN_FLOWS.md` contains first-pass text wireframes and interaction contracts; product-owner review and terminology confirmation remain. |
| UX-2 Visual system and interactive prototype | Not started | Requires approved UX-1 flows and a visual design/prototype artefact. |
| API-1 Contract alignment | In progress | `openapi/omegaplus-v1.yaml` and `tests/test_api_contracts.py` provide a draft machine-readable contract and schema checks; engineering approval, lifecycle/query/probability decisions, and HTTP provider verification remain. |
| APP-1 to APP-5 | Not started | Production implementation remains gated by API, security, operational and market release readiness. |

Track each stage independently as Not started, In progress, Blocked, or Complete. Report evidence (design link, contract, code, tests, or release artefact) for every completion claim. Do not report a percentage based only on planned screens or document volume.
