# OMEGAPLUS Application Visual System v1

**Status:** UX-2 specification draft  
**Workstream:** Application Experience  
**Scope:** Design tokens, responsive rules, reusable components, accessibility, and prototype behaviour.  
**Important:** This is a written visual-system specification. It is not a rendered mockup, interactive prototype, or implemented application.

## 1. Visual direction

OMEGAPLUS should read as a serious football analytics and decision-support product. The interface should emphasize evidence, market coverage, model readiness, uncertainty, and historical performance. Avoid sportsbook styling, casino motifs, promotional urgency, oversized odds, celebratory win/loss effects, and language that implies guaranteed outcomes.

Use a restrained dark-first analytics interface with a light theme supported by the same semantic tokens. Dense data should remain readable on small screens. Colour must never be the only carrier of meaning.

## 2. Design principles

1. **Evidence before confidence:** show the forecast, its market, timestamp, model/version, and evidence context together.
2. **Readiness is explicit:** distinguish available, research-only, blocked, stale, and abstained states.
3. **No false precision:** render only values returned by the engine/API; preserve precision and uncertainty supplied by the service.
4. **Progressive disclosure:** summaries first, detailed diagnostics on demand.
5. **Mobile-first:** prioritize one-column layouts and thumb-accessible controls; expand to multi-column layouts on larger screens.
6. **Consistent state handling:** loading, empty, error, offline, stale, permission, and abstention states use shared patterns.

## 3. Colour tokens

Use semantic tokens rather than hard-coded colours in components. Suggested initial values are a starting palette and require contrast testing before implementation.

| Token | Initial value | Intended use |
|---|---|---|
| canvas | #0B1020 | Main dark-theme background |
| surface-1 | #121A2B | Primary panels and cards |
| surface-2 | #1A263A | Raised panels and selected rows |
| border-subtle | #2B3850 | Dividers and card boundaries |
| text-primary | #F3F6FC | Primary content |
| text-secondary | #B4C0D2 | Supporting content |
| text-muted | #8795AA | Timestamps and low-priority metadata |
| accent | #65A8FF | Primary actions and selected navigation |
| success | #36B37E | Verified success/available state |
| warning | #E6AD4C | Caution, stale or incomplete evidence |
| danger | #E16B72 | Errors and blocked states |
| info | #72B7C8 | Informational state |

Light-theme equivalents must be defined before shipping. All text/background combinations must meet WCAG 2.2 AA contrast targets (4.5:1 for normal text, 3:1 for large text and relevant non-text UI boundaries). Do not use success/warning/danger colour alone: pair each state with text and, where useful, an icon.

## 4. Typography

Use a highly legible sans-serif family available across Android, Windows, macOS, and web. Prefer system UI fonts initially; avoid decorative display fonts.

| Style | Size / line height | Use |
|---|---|---|
| Display | 28 / 36 px | Screen title on wide layouts only |
| H1 | 24 / 32 px | Main screen title |
| H2 | 20 / 28 px | Major section heading |
| H3 | 16 / 24 px | Card and panel heading |
| Body | 14 / 20 px | Main data and explanatory copy |
| Body small | 12 / 18 px | Supporting details |
| Label | 11 / 16 px | Compact metadata; never critical instructions |
| Numeric | tabular figures | Scores, odds, percentages, counts, timestamps |

Use sentence case. Keep market names and team names readable; do not shrink critical data to fit a card.

## 5. Spacing, shape, and layout

- Base spacing unit: 4 px; preferred scale: 4, 8, 12, 16, 20, 24, 32, 40, 48.
- Card radius: 12 px; compact control radius: 8 px; pill radius only for compact status labels.
- Minimum interactive target: 44 × 44 CSS px where practical; never below platform accessibility minimums.
- Mobile content gutters: 16 px; tablet: 24 px; desktop: 32 px.
- Keep card content aligned to a consistent grid. Avoid horizontal scrolling for core workflows.
- Use sticky filter/selection controls only when they do not obscure content or keyboard focus.

### Responsive breakpoints

| Range | Layout |
|---|---|
| 0–599 px | Single column; bottom navigation for primary destinations; filters in a sheet |
| 600–899 px | Flexible two-column panels where content permits; compact navigation |
| 900–1199 px | Persistent side navigation; two-column workspace |
| 1200 px and above | Full application shell; three-column layouts only for genuinely independent panels |

Breakpoints are design guidance, not a substitute for content-driven testing.

## 6. Component specifications

### Application shell
- Brand label: OMEGAPLUS.
- Default landing destination: Home.
- Primary destinations: Home, Fixtures, Predictions, Performance.
- Secondary destinations: Multi-Match Builder, Command Centre, Research Reports, Strategy Lab, Settings.
- Mobile: primary destinations in a bottom bar; secondary destinations under More.
- Desktop: persistent side navigation with clear active state.

### Fixture card
Show teams, competition, kickoff in the user's configured timezone, fixture status, and available-market count. Include a clear action to open fixture details. Do not display invented odds or predicted outcomes in fixture-list cards.

### Filters
Provide date, country, competition, status, kickoff range, and text search where supported by the API. Show active filters as removable chips and provide a clear-all action. On mobile, use a filter sheet with an apply action and preserve the user's draft selections until applied or cancelled.

### Market readiness label
Use explicit labels:
- Available
- Research only
- Not yet supported
- Temporarily unavailable
- Stale data

A label must include explanatory text or a help affordance when the meaning is not self-evident. Never make a research-only market look selectable as a production forecast.

### Prediction panel
Display market and selection, forecast value/probability if returned, confidence only if the service defines it, model/version, generated timestamp, evidence summary, uncertainty/limitations, and status. Do not translate probability into confidence or infer missing values. Keep source provenance accessible.

### Evidence and diagnostics
Use expandable sections for form, home/away splits, goal patterns, head-to-head context, team availability, schedule congestion, and data quality—only where the backend provides the relevant evidence. Show missing evidence as missing, not as a negative finding.

### Command Centre
Provide a natural-language input, parsed-request preview, editable parameters, and explicit confirmation before submitting a request that triggers work. Show queued, running, succeeded, failed, and abstained states. Retrying must be safe against duplicate requests.

### Multi-Match Builder
Show selected fixtures and selected market legs as separate concepts. Validate each leg against current market readiness. Display combined calculations only when returned by a supported backend service; otherwise show a clear not-yet-supported state. Do not imply a recommendation or guarantee.

### Performance Centre
Separate settled results from pending, void, and excluded records. Show sample size, date range, market, calibration/accuracy metrics, and methodology. Never combine incompatible market populations without explicit labelling.

## 7. Interaction and feedback states

Every data-backed screen must define:
- **Loading:** stable skeletons that preserve layout; no fake sample forecasts.
- **Empty:** explain why there is no content and provide a relevant next action.
- **Error:** concise cause where known, retry action, and request/reference identifier where available.
- **Offline:** identify cached content and its last-updated time; disable actions that require connectivity.
- **Stale:** show the data timestamp and a refresh path; never silently present stale data as current.
- **Abstained:** clearly state that the engine did not issue a selection and show the reason supplied by the service.
- **Research-only/blocked:** explain that production forecasts are not available for that market.
- **Permission denied:** explain the missing permission and provide a route to settings or access request.

Use motion sparingly. Respect reduced-motion settings. Avoid flashing, pulsing urgency, and celebratory animations tied to match outcomes.

## 8. Accessibility and localization

- Target WCAG 2.2 AA.
- Support screen readers with meaningful labels, headings, landmarks, and state announcements.
- Ensure full keyboard navigation on web, visible focus, and logical focus order.
- Do not rely on colour, hover, or gesture alone.
- Support text scaling without clipping or hiding critical actions.
- Localize dates, numbers, decimal separators, and timezones. Store timestamps in a timezone-safe format and render the user's selected timezone.
- Default Nigeria-facing experience should support Africa/Lagos, but timezone must remain configurable.
- Provide accessible names for icon-only controls.

## 9. Prototype scope and data rules

The first interactive prototype should cover five flows:
1. Home dashboard to a fixture.
2. Fixture filters and selection.
3. Fixture detail to a market readiness state.
4. Prediction detail with evidence and uncertainty.
5. Command Centre request preview and confirmation.

Prototype interactions may use clearly labelled synthetic fixtures and forecast examples. Every synthetic value must be visibly marked **DEMO DATA** and must not be represented as a live engine result. Production integration must use the API contracts and release gates defined by the engine workstream.

## 10. UX-2 acceptance checklist

- [ ] Product owner approves the visual direction and terminology.
- [ ] Dark and light semantic token sets are documented and contrast-tested.
- [ ] Typography, spacing, breakpoints, and touch targets are specified.
- [ ] Shared components cover readiness, evidence, uncertainty, and abstention.
- [ ] Loading, empty, error, offline, stale, and permission states are specified.
- [ ] Accessibility and localization requirements are reviewed.
- [ ] Prototype data is clearly separated from live engine data.
- [ ] Five core prototype flows are reviewed on a narrow mobile viewport and desktop.

## 11. Decisions still requiring product-owner review

The following are provisional defaults, not finalized product decisions:
- Product name: OMEGAPLUS.
- Default screen: Home dashboard.
- Primary navigation label: Predictions.
- Multi-Match Builder initially under More on mobile.
- Dark-first visual theme with light theme support.
- Nigeria-facing timezone default: Africa/Lagos, configurable by the user.
