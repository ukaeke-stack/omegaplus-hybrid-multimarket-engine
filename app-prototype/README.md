# OMEGAPLUS application shell prototype

Mobile-first, static front-end concept for APP-1. Open `index.html` in a browser; no build step or server is required.

## Included
- Overview dashboard and workspace navigation
- Fixture discovery with search and competition/status filters
- Session-only fixture selection
- Prediction Centre workflow explanation
- Multi-Match research-set builder (no odds/accumulator calculation)
- Guided command navigation

## Safety and scope
All fixture rows are illustrative sample records, not verified real-world fixtures. No predictions, probabilities, odds, model outputs, API calls, authentication, persistence or production endpoints are implemented. The interface labels this explicitly. The forecast workflow remains unavailable until the API contract is approved and an actual provider/model service exists.

## Next integration gates
1. Product and engineering review of navigation, terminology and responsive behaviour.
2. API-1 contract approval.
3. Implement authenticated API client and typed generated contracts.
4. Replace sample fixture adapter with verified provider data.
5. Add forecast job polling and result/abstention views only after provider deployment.


## APP-2 fixture discovery increment
- Added country filtering and fixture-date filtering (the date field is a sample-data selector, not a live schedule calendar).
- Added fixture detail panel with explicit unverified/sample-data warning.
- Added select-visible and clear-visible bulk actions.
- Research-set selection now restores from browser sessionStorage for the current tab session; it is not account sync or server persistence.
- Added country and venue attributes to the six illustrative records.

All fixture attributes remain fictional sample data. No provider feed, API endpoint, authentication or prediction service is connected. Date filtering is ready for a future date-picker control but currently uses a date value supplied by the interface; no verified schedule is implied.


## APP-3 Prediction Centre increment
- Added fixture and market request configuration controls using the illustrative local fixture catalogue.
- Added a request-readiness action that explicitly blocks submission because no forecast provider is configured; it sends no network request.
- Added a forecast response empty state with slots for outcome, probability, calibration/confidence, uncertainty, model version, timestamp, provenance and warnings.
- Added abstention presentation guidance and example reason codes.
- Added a visible request lifecycle concept (validate, queue, process, return).

No prediction, probability, confidence score, request ID, queue job or result is fabricated. The Prediction Centre remains an interface prototype until API-1 is approved and a real provider/model service is implemented and deployed.


## APP-4 Multi-Match Builder increment
- Per-fixture market assignment from the prototype's illustrative market list.
- Manual reordering and sort modes (kick-off, country, competition).
- Duplicate prevention through fixture-ID keyed selection state.
- Local validation for empty sets and missing market assignments; validation does not approve fixture data or market definitions.
- Summary counters for selected fixtures, unique fixture IDs, market assignments and unverified records.
- JSON research-set export with a versioned schema label, explicit research-only record type, `submission_enabled: false`, and unverified-data flags.
- Market assignments and order are stored in browser sessionStorage only.

The export is a local research artifact, not a betting slip, odds accumulator, API submission, or verified forecast request. All available fixture records remain fictional sample data.


## APP-5 Command Centre increment
- Command parser supports navigation, fixture search, adding/removing a uniquely matched fixture, opening a named market in Prediction Centre, assigning a market to a selected fixture, clearing the research set and running local structural validation.
- Ambiguous fixture matches are reported instead of silently choosing one.
- Commands operate only on the six fictional sample fixture records and browser-session research state.
- Market selection changes only the local Prediction Centre form; no prediction call, API request, booking, bet or external operation is performed.
- Unsupported commands return a supported-command hint. Feedback uses a live status region for accessibility.


## APP-6 Application data-provider boundary
- Adds an explicit fixture-provider adapter and forecast-provider adapter. UI fixture discovery reads normalized records through the fixture adapter.
- Provider status includes provider kind, source identity, verification state, live-connection state and source timestamp availability.
- The only fixture adapter currently available is a local illustrative sample catalogue; every record is explicitly unverified and non-live.
- The forecast adapter is deliberately unconfigured and returns a structured unavailable result with reason code `forecast_provider_not_configured`. It makes no HTTP request.
- UI surfaces fixture provenance and forecast-provider availability. No production credentials, endpoints, live feed or model service are introduced.
- Future provider implementations must conform to these adapter methods and must preserve source timestamps, provenance and verification flags; an unavailable or stale source must remain unavailable rather than being silently replaced with sample data.


## APP-7 Fixture Data Contract and Validation
- Fixture adapter records now carry an explicit IANA timezone, source identity, boolean verification/live flags and nullable source timestamp.
- A pure validator checks required text fields, distinct teams, real ISO calendar dates, 24-hour kickoff values, IANA timezone validity, fixture status enum, provenance flags and timestamp syntax.
- Catalogue validation detects duplicate fixture IDs. Freshness is evaluated only when a source timestamp exists; missing timestamps produce `freshness_unknown`, not a false fresh result. Stale and future timestamps are not accepted as fresh.
- Validation statuses are `invalid`, `stale`, `freshness_unknown`, `valid_unverified` and `valid_verified`. Schema validity never changes a provider's verification flag.
- Current sample records deliberately have no source timestamp and remain unverified/non-live. Their freshness is unknown. No real fixture verification or provider freshness is implied.
- The Fixture Discovery panel reports contract counts. This increment does not add a live provider or connect forecast requests.


## APP-8 Automated fixture-contract tests
- The pure fixture contract validator is extracted to `fixture-contract.js`, shared by the browser prototype and Node's built-in test runner.
- Run from the repository root: `node --test tests/app-prototype/fixture-contract.test.js`.
- Tests cover valid and unverified records, required fields, identical teams, invalid calendar dates, kickoff formatting, IANA timezone validation, unsupported statuses, missing/stale/future source timestamps, explicit verification state and duplicate IDs.
- These tests validate the frontend fixture contract only; they do not verify real-world fixture truth or provider authenticity.


## APP-9 Forecast-readiness gating
- Research-set selection remains available for inspection and offline research, including sample records.
- Each selected fixture displays its contract status and issue codes. The builder validator reports structural issues and forecast-readiness blockers.
- A fixture is forecast-eligible only when the shared contract validator returns `valid_verified` (including a present, fresh source timestamp), and a market assignment exists.
- Prediction Centre applies the same fixture gate and separately reports the unconfigured forecast provider. A valid fixture alone cannot make a request executable.
- Research JSON includes per-fixture contract status/issues and aggregate readiness blockers. It always remains `submission_enabled: false`; export is not a forecast request.
- Added tests for unverified/freshness-unknown fixtures, missing markets, unavailable provider and the all-gates-satisfied case.
- Provider verification is trusted only as a provider-supplied flag at this prototype boundary; authenticity and provider trust still require approved production integration.


## APP-10 Research-set request schema and validation boundary
- Added a provisional, machine-readable JSON Schema for the exported research-set artifact and a shared pure-JavaScript validator.
- Export is rejected unless the full request shape, required fields, timestamp/date/time formats, unique fixture IDs, fixture status, IANA timezone, summary consistency and research-only flags validate.
- Market keys are allow-listed to the four values currently exposed by this prototype: `match_result`, `over_2_5`, `both_teams_to_score`, and `double_chance`. Unknown market keys and additional object properties are rejected.
- The schema is explicitly provisional: API-1 engineering approval is still pending. It does not authorize a production endpoint, forecast request or provider integration.
- Run all app-prototype contract tests with `node --test tests/app-prototype/*.test.js`.
- Live fixture-provider and forecast-service integrations remain separate blockers.


## APP-11 Research-set serialization and API adapter boundary
- Added a pure serializer that validates before serialization, emits JSON, parses the serialized body back, and revalidates the round-trip representation.
- Serializer failures use a normalized error envelope: `code`, `path`, and a stable human-readable `message`.
- The browser export now uses serializer output rather than directly stringifying the request object.
- Added a preparation-only API adapter boundary. It produces an explicit `prepared_not_submitted` envelope and never performs network I/O or invents an endpoint URL.
- Added automated tests for successful round-trip equality, invalid request rejection, normalized errors, content type and the non-submission adapter guarantee.
- Corrected escaped newline artifacts in APP-10 script references/export code so browser scripts are valid source.
- Run tests with `node --test tests/app-prototype/*.test.js`.
- API-1 approval, live fixture provider and forecast service remain separate integration blockers.


## APP-12 Research-set lifecycle and request-state management
- Added a request lifecycle state manager with explicit `draft`, `validated`, `prepared`, `rejected` and `cancelled` states. Illegal transitions are rejected.
- Each lifecycle record carries a request ID, stable correlation ID, content fingerprint, timestamps and an append-only event history. Identity remains stable when the same request is prepared again.
- Duplicate preparation is idempotent. Repeated creation of identical, non-cancelled request content reuses its existing lifecycle record; changed content receives a new identity.
- Added a repository boundary with browser `sessionStorage` support and an in-memory fallback. This is tab-session persistence, not account, cross-device or server persistence.
- Export now passes through lifecycle validation and preparation before the JSON file is created. Submission is explicitly disabled and cannot be triggered by the lifecycle manager.
- Automated tests cover transitions, duplicate handling, identity stability, invalid requests, cancellation, repository recovery and event history.
- Run all app prototype tests with `node --test tests/app-prototype/*.test.js`.
- API-1 approval, live fixture provider and forecast service remain separate blockers.


## APP-13 Research request history and recovery interface
- Added a Request History screen with session-scoped request records, lifecycle status, request/correlation IDs and timestamps.
- Users can inspect request fixture assignments, validation errors and lifecycle events.
- Prepared exports can be downloaded again from history without creating another request or changing request identity.
- Eligible local records can be cancelled. Invalid state transitions remain blocked by the lifecycle manager.
- Added refresh support and explicit messaging that history is browser-session-only, not account/server sync.
- The history view never exposes a submit action. All exports remain prepared, not submitted.
- Run all app prototype tests with `node --test tests/app-prototype/*.test.js`.


## APP-14 Application interaction and usability verification
- Added automated application-shell interaction contract tests covering navigation-to-view consistency, fixture discovery controls, builder controls, command routing, request history actions, mobile navigation accessibility and disabled forecast submission.
- Hardened the request-history repository fallback: if browser session storage writes fail, affected records remain readable from the in-memory fallback and are included in history listing.
- Added direct Request History shortcuts and a command example so users can discover request recovery without knowing the route name.
- Mobile navigation now declares its controlled sidebar and initial expanded state for assistive technology.
- These checks are Node-based integration-contract tests, not a full real-device/browser automation run. Visual QA across Android browsers and screen sizes remains outstanding.
- Run all prototype checks with `node --test tests/app-prototype/*.test.js`.


## APP-15 Browser-level end-to-end verification
- Added a Chromium-driven browser workflow using Playwright and Node's built-in test runner; no application runtime dependency or production endpoint was added.
- The browser test serves the static prototype locally and exercises navigation, fixture search/detail/selection, market assignment, prepared JSON download, request history inspection, export recovery, cancellation, refresh persistence, command navigation and mobile menu state.
- Browser page errors are treated as test failures.
- Fixed a builder rendering defect discovered during end-to-end test preparation: fixture assessment is now defined for each selected fixture before contract status and issue details are rendered.
- CI installs Playwright and Chromium, then runs all app-prototype tests, including the real browser workflow.
- This is automated Chromium coverage at desktop and mobile viewport sizes. It is not a physical Android-device test, and it does not verify live provider/API integration.


## APP-16 Client-side rendering and session-state hardening
- Added a shared HTML-escaping function and applied it to dynamic fixture text rendered in discovery, details and builder views; request-history text uses the same escaping function.
- Session selection restoration now rejects non-array data and ignores unknown fixture IDs.
- Builder restoration validates object/array shapes, retains only selected known fixtures, and allow-lists market keys before rendering or reuse.
- Added regression checks for escaped dynamic content, malformed session-state guards, market allow-listing and the unchanged offline forecast boundary.
- This is defensive client-side hardening, not a security audit, penetration test, authentication layer or server-side authorization control.


## APP-17 API integration and authentication boundary
- Added an isolated API-client factory with a fixed research-request route, HTTPS-only base URL validation, and an explicit injected transport. It has no default browser fetch/XHR implementation and is not loaded by the prototype shell.
- Requires an injected short-lived access-token provider. The token is sent only in the Authorization header; the client does not persist tokens or accept credentials in the URL.
- The current local research export remains blocked from submission unless a future, separately approved request explicitly sets the API submission gate. The existing prototype export uses `submission_enabled: false`.
- Transport failures, authentication failures and API error envelopes are normalized; arbitrary exception text and unapproved server error codes are not reflected to the UI.
- Added tests for HTTPS enforcement, required adapters, no-submit prototype behavior, bearer-header construction, missing/failed authentication, error sanitization, malformed responses and the unwired network boundary.
- This is an integration seam and authentication contract, not an implemented login/session system. No endpoint, token issuer, backend, CORS policy, refresh-token flow, authorization policy or production credentials exist. API-1 approval remains mandatory before connection.


## APP-17 API integration and authentication boundary
- Added an isolated API-client factory with a fixed research-request route, HTTPS-only base URL validation, and an explicit injected transport. It has no default browser fetch/XHR implementation and is not loaded by the prototype shell.
- Requires an injected short-lived access-token provider. The token is sent only in the Authorization header; the client does not persist tokens or accept credentials in the URL.
- Submission requires an approved API configuration and an explicit per-call submission gate. The current APP-10 research export schema requires `submission_enabled: false`, so current prototype exports cannot pass this gate.
- Serialization and response validation are injected; no unapproved production response schema is invented.
- Transport failures, authentication failures and API error envelopes are normalized; arbitrary exception text and backend message bodies are not reflected to the UI.
- Added tests for HTTPS enforcement, required adapters, no-submit prototype behavior, bearer-header construction, missing/failed authentication, error sanitization and malformed responses.
- This is an isolated integration seam, not an implemented login/session system. No endpoint, token issuer, backend, CORS policy, refresh-token flow, authorization policy or production credentials exist. API-1 approval remains mandatory before connection.


## APP-18 Authentication session lifecycle contract
- Added an isolated in-memory session state manager for a future approved identity-provider adapter.
- Session establishment validates opaque access-token syntax, subject, future expiry and bounded role labels. Public state snapshots never expose the access token.
- Session reads enforce expiry and clear credentials; logout and explicit revocation also clear credentials and advance a generation counter.
- Local role checks are presentation hints only; protected operations still require server-side authorization.
- No login UI, token issuer, refresh flow, network call, browser storage, production credentials or backend authorization was added. The module is not loaded by the app shell.
- Added automated tests for valid/invalid establishment, token non-disclosure, expiry, logout, revocation, role-hint behavior and the offline/no-storage boundary.
- Run all app prototype checks with `node --test tests/app-prototype/*.test.js`.
- API-1 approval, identity-provider integration, server-side authorization policy, live fixture provider and forecast service remain blockers.


## APP-18 Backend response contract and forecast-job lifecycle (provisional)
- Added a versioned JSON Schema and pure JavaScript validator for the asynchronous research-job response envelope. Required identity fields are `request_id`, `job_id`, `schema_version`, `status`, `created_at` and `updated_at`.
- Defined the six proposed states: `accepted`, `queued`, `processing`, `completed`, `failed` and `abstained`. Completed responses require a result object; failed responses require a stable error code; abstained responses require a reason code. Active states cannot carry terminal payloads.
- Added transition validation that preserves request/job identity, prevents status regressions and makes terminal states immutable (same-state observations remain idempotent).
- Added a pure polling-delay policy: honor a valid server hint within configured bounds, otherwise use bounded exponential backoff. This helper creates no timers and performs no polling/network calls.
- Added automated tests for all states, malformed envelopes, terminal payload rules, transition legality, timestamp ordering, polling bounds and absence of direct network/timer APIs.
- This contract is a draft for API-1 review, not an approved backend contract. It is not wired into the app or APP-17 API client. No endpoint, job queue, worker, forecast result service or live polling exists; submission remains disabled.


## APP-19 Forecast result contract and validation
- Added a provisional, versioned JSON Schema and pure JavaScript validator for forecast result envelopes.
- Each result carries stable result/request IDs, generation time, model name/version, explicit calibration status, per-fixture/per-market outcomes, uncertainty metadata and source provenance.
- Outcome probabilities must be finite values in [0,1] and sum to 1 within a 0.0001 tolerance for each market. Duplicate fixture, market and outcome identifiers are rejected.
- A selected outcome must exist in its outcome distribution. Confidence scores are bounded and labeled by basis; they are not interchangeable with calibrated probabilities.
- A model marked calibrated must identify its calibration method, reference dataset and calibration timestamp. Unknown or uncalibrated status is permitted and must not be represented as calibrated.
- Provenance records identify source type and data-as-of time. The contract validates structure and consistency only; it does not establish source truth, model quality, calibration performance or prediction accuracy.
- Automated tests cover malformed envelopes, probability bounds/sums, duplicate identities, selected outcomes, uncertainty intervals, calibration evidence and provenance.
- This contract is provisional and is not connected to the app shell, API client, forecast-job lifecycle or a live model. No forecast result is generated by this prototype; submission remains disabled.


## APP-20 Forecast-result interpretation and rendering
- Added a renderer that accepts APP-18 job observations and requires both the job-response and APP-19 forecast-result validators to pass before displaying completed prediction cards.
- Completed cards display outcome probability distributions separately from confidence indicators. Missing confidence remains unavailable; it is never inferred from probability.
- Cards show selected outcomes only when supplied, uncertainty level/explanation/optional range, model and calibration metadata, generation time, source provenance and warnings.
- Active jobs show progress-only states. Failed and abstained jobs have distinct explanations and reason codes, with no fabricated probability or confidence.
- Dynamic values are HTML-escaped. Invalid envelopes fail closed without showing forecast values.
- Added `window.renderOmegaForecastObservation(job)` as a provider-to-view handoff. It performs rendering only; it does not submit requests, poll, fetch, or generate forecasts.
- Added automated rendering tests for completed, active, failed, abstained, malformed, missing-confidence and HTML-injection cases.
- Run all app-prototype tests with `node --test tests/app-prototype/*.test.js`.
- No live provider, forecast API, polling, or submission was enabled. API-1 approval and actual fixture/model integrations remain blockers.


## APP-20 browser rendering integration
- Added a real Chromium integration test that opens the Prediction Centre, mounts a validated completed response through the app's render handoff, verifies probability/confidence/provenance content, rejects malformed results, and checks HTML-injection escaping.
- Added responsive presentation styles for forecast cards and explicit failed/abstained/invalid states.


## APP-21 Forecast-result history and comparison
- Added an append-only, session-scoped observation ledger for validated APP-18 job responses. Completed results must also pass APP-19 validation and match the request ID.
- Records accepted, queued, processing, completed, failed and abstained observations. It enforces job state transitions, rejects conflicting duplicate identities and treats exact repeats as idempotent.
- Uses browser session storage only through an explicit storage adapter; quota/security errors preserve in-memory access for the page lifetime. No server/account sync is implied.
- Added Forecast History workspace with observation counts, timestamps, job status, failure/abstention reasons and comparison actions.
- Compares the latest two completed snapshots for a request: model/version and calibration changes, data timestamps, fixture/market changes, selected outcome changes, uncertainty changes, and matching outcome probability/confidence deltas.
- Missing outcomes or confidence are marked not comparable; the comparison does not infer, fill or renormalize values.
- Added unit tests for validation, state transitions, idempotency, persistence fallback, result comparisons and missing values. Added browser integration coverage for history display and comparison.
- Run all prototype tests with `node --test tests/app-prototype/*.test.js`.
- History is not a model performance report. It does not establish prediction accuracy or calibration. No live API, polling, or forecast provider was connected.


## APP-22 Forecast outcome reconciliation and evaluation
- Added a validated settlement evidence contract linked to the original forecast result, fixture and market identities.
- Settled records require explicit verified status, an actual outcome, settlement timestamp and source evidence. Void, postponed, abandoned and unverified records remain excluded from metrics.
- Reconciliation rejects identity mismatches and outcomes absent from the original forecast.
- Computes multiclass mean-squared Brier score, log loss (including explicit infinite-loss handling for zero-probability outcomes), and selected-outcome accuracy where a selection exists.
- Aggregate output reports eligible sample size and exclusions. Calibration bins remain withheld pending an approved minimum-sample and binning policy.
- This is a pure evaluation contract for supplied snapshots and evidence. It does not fetch results, independently authenticate sources, settle bets, or claim live OMEGAPLUS performance.
- Run all prototype tests with `node --test tests/app-prototype/*.test.js`.


## APP-23 Historical performance reporting safeguards
- Added descriptive reporting grouped by model name/version and market key, re-reconciling supplied snapshot/settlement pairs through APP-22 before inclusion.
- Duplicate settlement IDs, invalid evidence and non-settled outcomes are excluded and counted.
- Default minimum reporting sample is 30 per model-version/market group; below-threshold groups expose no aggregate metrics.
- Reports include Brier score, log loss and selected-outcome accuracy only for reportable groups, plus sample size and forecast-time coverage.
- Calibration bins remain disabled. Forecast-time versus kickoff ordering is not present in the current contract, so reports explicitly prohibit pre-match performance claims.
- No live results retrieval, source authentication, fixture-time verification or production accuracy claims are added.


## APP-24 Paired benchmark comparison safeguards
- Added paired model comparisons using only exact shared fixture, market and verified actual-outcome cohorts.
- Every snapshot/settlement pair is reconciled through APP-22. Invalid, unresolved and duplicate evidence is excluded and counted.
- Compares paired per-event Brier-score differences (model A minus model B) and provides deterministic percentile-bootstrap intervals only when the default minimum of 30 paired events is met.
- Below-threshold metrics and intervals are suppressed. Different markets and unpaired records are never compared.
- Output explicitly prohibits statistical-significance, causal and model-superiority claims; intervals are descriptive uncertainty only.
- Added tests for exact cohort matching, sample suppression, deterministic intervals, market separation, duplicate IDs and interpretation guardrails.
- Run all prototype tests with `node --test tests/app-prototype/*.test.js`.
- No live results, source authentication, kickoff-time verification, calibration assessment or production-performance claim is added.


## APP-25 Forecast temporal integrity audit
- Added a standalone audit that checks forecast generation time against verified fixture kickoff evidence and settled-result timestamps.
- Every candidate must first reconcile through APP-22; fixture identity and fixture-provider evidence are checked before timing is assessed.
- Forecasts generated at or after kickoff are excluded. Missing, malformed, unverified or mismatched timing evidence is marked unknown or invalid, never assumed pre-match.
- Reports forecast lead time and explicit eligibility counts. It does not authenticate providers or change APP-23 historical metrics.
- Added tests for pre-match, at/after-kickoff, missing evidence, identity mismatch, timestamp format, settlement chronology and evidence validation.
- Run all prototype tests with `node --test tests/app-prototype/*.test.js`.
- This is an audit boundary for supplied evidence; no live fixture schedule or result feed is connected.


## APP-26 Pre-match-only historical performance subset
- Added a separate report composer that passes each supplied forecast/settlement/timing record through APP-25 temporal integrity before including it in APP-23 descriptive metrics.
- Only records with verified pre-kickoff timing and reconciled settlement evidence enter the subset. Forecasts at/after kickoff, unknown timing and invalid evidence are counted and excluded.
- APP-23 minimum sample thresholds remain active; original APP-23 reporting is unchanged.
- Supplied timing verification flags and source identifiers are not independently authenticated. No calibration, causality, model-superiority or production-performance claim is made.
- Run all checks with `node --test tests/app-prototype/*.test.js`.
