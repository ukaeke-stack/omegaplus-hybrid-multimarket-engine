# OMEGAPLUS Application UX Wireframes — v1

**Stage:** UX-1 — information architecture and low-fidelity screen layouts  
**Status:** Initial specification; not a visual design or implemented interface  
**Targets:** Android-first responsive mobile, with desktop web support  
**Timezone policy:** Display in the user's configured timezone; exchange timestamps with the API in timezone-aware UTC.

## 1. Global application shell

### Mobile layout

```text
┌──────────────────────────────────┐
│ OMEGAPLUS             [Alerts] [⋮]│
├──────────────────────────────────┤
│ Page title                       │
│ Context / date / status          │
│                                  │
│ Main page content                │
│                                  │
│                                  │
├──────────────────────────────────┤
│ Home  Fixtures  Picks  Commands  │
│                         More     │
└──────────────────────────────────┘
```

- Bottom navigation contains five destinations: Home, Fixtures, Predictions, Commands, More.
- More opens Research Reports, Multi-Match Builder, Performance Centre, Strategy Lab, and Settings.
- Keep the current page title visible; use a back control for nested details.
- Do not hide important market-readiness or data-quality warnings inside overflow menus.

### Desktop layout

```text
┌────────────────┬──────────────────────────────────────────────┐
│ OMEGAPLUS      │ Page title                   Search  Profile │
│                ├──────────────────────────────────────────────┤
│ Home           │                                              │
│ Fixtures       │ Main content                                 │
│ Predictions    │                                              │
│ Commands       │                                              │
│ Reports        │                                              │
│ Builder        │                                              │
│ Performance    │                                              │
│ Strategy Lab   │                                              │
│ Settings       │                                              │
└────────────────┴──────────────────────────────────────────────┘
```

- Persistent sidebar; content width remains readable on large displays.
- Tablet layouts may collapse the sidebar to icons with accessible labels.

## 2. Home dashboard

### Purpose
Give the user a truthful snapshot of available activity and system status, not an unsupported claim about prediction quality.

### Layout

```text
┌──────────────────────────────────┐
│ Good evening                     │
│ Monday, 14 December 2026          │
├──────────────────────────────────┤
│ ENGINE STATUS                    │
│ Data: [fresh / delayed / unknown]│
│ Forecast service: [status]       │
│ Research markets: [count]        │
├──────────────────────────────────┤
│ TODAY'S FIXTURES                  │
│ [Search fixtures] [View all]     │
│ Competition / kickoff / status   │
├──────────────────────────────────┤
│ RECENT REQUESTS                  │
│ Request • market • status        │
├──────────────────────────────────┤
│ SAVED SELECTIONS                 │
│ Saved item • fixture • market    │
├──────────────────────────────────┤
│ Home Fixtures Picks Commands More│
└──────────────────────────────────┘
```

### Behaviour
- Date and greeting derive from local time and configured timezone.
- Counts and service statuses come from APIs and include an as-of timestamp.
- If no data is available, show an explicit empty state; never show invented counts.
- Tapping a fixture opens Fixture Detail; tapping a request opens its result or failure detail.

## 3. Fixtures screen

### Purpose
Find and select verified fixtures.

### Layout

```text
┌──────────────────────────────────┐
│ Fixtures                         │
│ [‹] [Date picker] [›]            │
│ [Country ▼] [Competition ▼]      │
│ [Status ▼] [Kickoff window ▼]    │
│ [Search team or competition ...] │
├──────────────────────────────────┤
│ SELECTED: 0              [Review] │
├──────────────────────────────────┤
│ ENGLAND • Premier League         │
│ 18:30  Home Team v Away Team     │
│ Scheduled • source updated time │
│ [View]                     [+]   │
├──────────────────────────────────┤
│ SPAIN • La Liga                  │
│ 20:00  Home Team v Away Team     │
│ Scheduled • source updated time │
│ [View]                     [+]   │
└──────────────────────────────────┘
```

### Controls and rules
- Date picker defaults to today in the configured timezone.
- Filters: country, competition, fixture status, kickoff window.
- Search supports team and competition names.
- Fixture cards show local kickoff, competition, home/away teams, fixture status, and data freshness.
- Add/remove control adds a fixture to a temporary selection tray; selection does not submit a forecast.
- Selection tray shows selected fixture count and allows review/removal.
- Pagination or incremental loading must preserve active filters.
- Postponed, cancelled, abandoned, live, completed, and unverified states must be visually distinct.
- Live/completed fixtures cannot be submitted as pre-match forecasts. Postponed/cancelled/abandoned fixtures are not eligible unless the API explicitly defines a supported workflow.

## 4. Fixture Detail screen

### Purpose
Show verified match information and the markets the engine says are available.

### Layout

```text
┌──────────────────────────────────┐
│ [Back] Fixture details           │
│ Competition • season             │
│                                  │
│ Home Team       v      Away Team │
│          19:45 local             │
│ Status: Scheduled                │
│ Data checked: timestamp          │
├──────────────────────────────────┤
│ AVAILABLE MARKETS                │
│ Over 2.5       Research only     │
│ Match result   Planned           │
│ BTTS           Unavailable       │
├──────────────────────────────────┤
│ [Choose market]                  │
│ [Add fixture to selection]       │
│                                  │
│ Fixture sources / corrections    │
└──────────────────────────────────┘
```

### Behaviour
- Market rows are rendered from the API catalogue, not a hard-coded client list.
- Each row shows readiness and a short explanation.
- A planned or unavailable market cannot be requested.
- Research-only requests require explicit opt-in and a visible research-only warning.
- Fixture identity, kickoff, competition and status are read-only API data.
- If source records conflict, show a conflict warning and disable forecast submission until resolved.

## 5. Prediction Detail screen

### Purpose
Present the engine's returned output without altering it or overstating certainty.

### Layout

```text
┌──────────────────────────────────┐
│ [Back] Prediction detail         │
│ Fixture • kickoff • competition  │
├──────────────────────────────────┤
│ MARKET: [market name]            │
│ STATUS: Research only            │
│                                  │
│ Engine output                    │
│ Outcome / probability            │
│ Outcome / probability            │
│                                  │
│ Abstention / warnings (if any)   │
├──────────────────────────────────┤
│ EVIDENCE                         │
│ Model and version                │
│ Forecast timestamp               │
│ Dataset / feature versions       │
│ Coverage and sample size         │
│ Evaluation and calibration       │
│ Uncertainty / limitations        │
├──────────────────────────────────┤
│ [Save prediction] [Share details]│
└──────────────────────────────────┘
```

### Behaviour
- Display probabilities and labels exactly as returned by the API.
- Never derive a confidence percentage from probability in the client.
- Never describe an output as guaranteed, safe, or certain.
- Show abstention as a valid engine response, not as an error.
- Clearly separate model probabilities from bookmaker prices and any user-entered odds.
- Show forecast timestamp and model version on every result.
- Save/share actions preserve the prediction ID and its immutable original output.

## 6. Command Centre

### Purpose
Allow natural-language requests while making the parsed intent visible before execution.

### Layout

```text
┌──────────────────────────────────┐
│ Command Centre                   │
│                                  │
│ What would you like to analyse?  │
│ [Type a request................] │
│                         [Review] │
├──────────────────────────────────┤
│ EXAMPLE REQUESTS                 │
│ Today's Premier League fixtures  │
│ Evening Over 2.5 research        │
│ Analyse selected fixture         │
├──────────────────────────────────┤
│ REQUEST PREVIEW                  │
│ Date / timezone                  │
│ Competition / fixture IDs        │
│ Requested markets                │
│ Filters and unsupported items    │
│ [Edit]                 [Confirm] │
├──────────────────────────────────┤
│ REQUEST STATUS / RESULT          │
└──────────────────────────────────┘
```

### Behaviour
- Initial submit parses intent only; it does not immediately run an ambiguous or costly operation.
- Preview must show resolved date/timezone, fixture IDs, markets, filters, and excluded/unsupported parts.
- If multiple fixtures match ambiguously, request clarification.
- User confirms before execution.
- Show queued/running/succeeded/failed/abstained states and allow safe retry using an idempotency key.
- Commands never authorize betting or external transactions.

## 7. Multi-Match Builder

### Purpose
Let users explicitly assemble a set of fixture-market selections.

### Layout
- Selection summary at top: number of fixtures and number of legs.
- Each leg displays fixture, kickoff, market, forecast status, and remove action.
- Validation section lists unsupported, stale, duplicate, or ineligible legs.
- Combined output area remains hidden until the server validates the request.
- Server-returned combined metrics must disclose assumptions and correlation limitations.
- If price inputs or correlation treatment are missing, withhold unsupported combined odds/probability/EV figures.

## 8. Research Reports

Separate report cards for:
- OMEGAPLUS daily board.
- Daily Deep Football Picks.
- Global Correct-Score Research.

Each report must show its own rules, report date/timezone, generation timestamp, source/provenance details, fixture status, and settlement/results status. Do not merge their selections or performance denominators by default.

## 9. Performance Centre

### Required views
- Overview: issued, eligible, settled, void, missing and excluded counts.
- Market breakdown: separate metrics for each market.
- Model/version breakdown.
- Competition and time-period filters.
- Calibration view and probability buckets where sample size supports them.
- Historical prediction ledger with original timestamp and settlement status.

Every rate must show its numerator, denominator, and sample size. Suppress or clearly qualify statistics where sample sizes are inadequate. Never silently omit voids or missing outcomes.

## 10. More and Settings

More destinations: Reports, Builder, Performance, Strategy Lab, Settings.

Settings include:
- Display timezone and kickoff presentation.
- Notification preferences.
- Accessibility preferences.
- Account/session controls.
- Privacy, data export and deletion entry points.

## 11. Shared component inventory

- App header and navigation.
- Date picker and filter chips.
- Competition group heading.
- Fixture card and fixture status label.
- Selection tray and selection row.
- Market row and readiness label.
- Prediction outcome/probability row.
- Evidence panel and provenance list.
- Warning, abstention, stale-data and error banners.
- Request preview and job-status indicator.
- Empty state, loading skeleton and retry action.

All status labels require text; colour alone must never convey meaning.

## 12. UX-1 acceptance checklist

- [x] Primary destinations and navigation hierarchy defined.
- [x] Mobile and desktop shell layouts documented.
- [x] Home, Fixtures, Fixture Detail, Prediction Detail and Command Centre low-fidelity layouts documented.
- [x] Multi-Match Builder, Research Reports, Performance Centre and Settings requirements documented.
- [x] Fixture selection and command confirmation behaviours specified.
- [x] Market readiness, abstention, stale data, provenance and uncertainty display rules specified.
- [ ] User review of terminology and navigation.
- [ ] Accessibility review of the wireframes.
- [ ] UX-1 sign-off before moving to polished visual design.

## 13. Open decisions for user review

These decisions do not block initial wireframes but must be resolved before visual design is finalized:
1. Product name shown in the app header: OMEGAPLUS or OMEGAPLUS Engine.
2. Default home page: dashboard or fixtures.
3. Whether the primary prediction navigation label should be “Predictions” or “Prediction Centre”.
4. Whether the multi-match builder should be a top-level destination or remain under More until its calculations are validated.
