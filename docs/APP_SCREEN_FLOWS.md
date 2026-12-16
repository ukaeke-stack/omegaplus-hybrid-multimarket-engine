# OMEGAPLUS Application Screen Flows

**Status:** UX-1 working artefact — text wireframes and interaction contracts.  
**Scope:** Product design only. This document does not claim that the API, authentication service, forecast-serving path, or frontend has been implemented.

## 1. Navigation model

### Mobile (compact bottom navigation)

```text
┌────────────────────────────────────┐
│ OMEGAPLUS                 [Profile]│
│                                    │
│         Current screen             │
│                                    │
├────────────────────────────────────┤
│ Home  Fixtures  Predict  Commands  More │
└────────────────────────────────────┘
```

- Home: daily overview, recent requests, saved selections, service/data status.
- Fixtures: date, competition and status filters; search and selection.
- Predict: selected fixture(s), available markets and returned forecasts.
- Commands: natural-language request, parsed preview and confirmation.
- More: Research Reports, Multi-Match Builder, Performance, Strategy Lab, Settings.

### Desktop

```text
┌────────────────┬──────────────────────────────────────────────┐
│ OMEGAPLUS      │ Page title                 Date / Profile     │
│                ├──────────────────────────────────────────────┤
│ Home           │                                              │
│ Fixtures       │               Main workspace                 │
│ Prediction     │                                              │
│ Command Centre │                                              │
│ Multi-Match    │                                              │
│ Research       │                                              │
│ Performance    │                                              │
│ Strategy Lab   │                                              │
│ Settings       │                                              │
└────────────────┴──────────────────────────────────────────────┘
```

Desktop uses a persistent left navigation rail. On small screens, secondary destinations move under More; no essential action may require hover.

## 2. Core screen wireframes

### A. Home

```text
┌────────────────────────────────────┐
│ OMEGAPLUS                     [≡]  │
│ Today · configured timezone        │
├────────────────────────────────────┤
│ Engine status: Research / Serving  │
│ Data freshness: timestamp + status │
├────────────────────────────────────┤
│ Today's fixtures                   │
│ [Browse fixtures]                  │
├────────────────────────────────────┤
│ Saved selections                   │
│ Empty state or saved items         │
├────────────────────────────────────┤
│ Recent analyses                    │
│ Fixture · market · timestamp       │
│ Result status                      │
├────────────────────────────────────┤
│ Research reports                   │
│ Daily board · Deep picks · Scores  │
└────────────────────────────────────┘
```

Rules:
- Status labels must be sourced from service metadata; never infer operational health from a successful page load.
- The daily reports remain separate products with separate inclusion rules and provenance.
- A missing feed produces an explicit unavailable state, not a fabricated fixture count.

### B. Fixtures

```text
┌────────────────────────────────────┐
│ Fixtures                           │
│ [Date] [Country] [Competition]     │
│ [Kickoff window] [Status]           │
│ [Search team / competition...]     │
├────────────────────────────────────┤
│ Competition name                   │
│ 14:00  Home Team       Away Team   │
│        Fixture status    [Select]  │
│ 16:30  Home Team       Away Team   │
│        Fixture status    [Select]  │
│                                    │
│ Selected: 1             [View tray]│
└────────────────────────────────────┘
```

Interactions:
1. Date defaults to the user's configured timezone; timestamps exchanged with the service remain timezone-aware UTC.
2. Filters combine predictably and remain visible when results are refreshed.
3. Search is explicit; no fuzzy result is silently selected.
4. Selecting a fixture adds its stable fixture ID to a temporary tray. It does not submit a forecast.
5. Tapping a card opens Fixture Detail. A separate selection control adds/removes it.

Fixture states: scheduled, postponed, cancelled, live, completed, unverified, and unavailable. The state is shown as text as well as colour. Live/completed fixtures cannot enter a pre-match request. Postponed/cancelled/unverified fixtures are not silently substituted.

### C. Fixture Detail and market selection

```text
┌────────────────────────────────────┐
│ [Back] Fixture detail              │
│ Competition · round                 │
│ Home Team       vs       Away Team │
│ Kickoff · timezone · fixture status│
│ Source freshness / verification    │
├────────────────────────────────────┤
│ Available markets                  │
│ ○ Market A   Research-only         │
│ ○ Market B   Approved for serving  │
│ ○ Market C   Planned                │
│                                    │
│ [Why unavailable?]                │
│ [Request selected market]          │
└────────────────────────────────────┘
```

Rules:
- The server's market catalogue is authoritative. The client must not hard-code availability.
- Each market carries its readiness state and settlement definition.
- Planned and research-only markets remain visibly gated and cannot be presented as live recommendations.
- The user must explicitly select the market; no default market is silently submitted.
- The request summary shows fixture ID, market ID, kickoff and readiness before submission.

### D. Prediction Detail

```text
┌────────────────────────────────────┐
│ [Back] Prediction                  │
│ Fixture · competition · kickoff    │
│ Market · readiness state           │
├────────────────────────────────────┤
│ Forecast status                    │
│ Probability / distribution         │
│ Uncertainty / abstention            │
├────────────────────────────────────┤
│ Evidence                           │
│ Model + version                    │
│ Forecast timestamp                 │
│ Data coverage and freshness        │
│ Evaluation cohort and sample size  │
│ Known limitations / warnings      │
├────────────────────────────────────┤
│ [View raw provenance] [Save]       │
└────────────────────────────────────┘
```

Rules:
- Render the forecast exactly as returned by the engine. The client cannot calculate, round into a different claim, rank, or overwrite probabilities.
- Show probability and confidence as different concepts. Do not display a confidence percentage unless the API defines its semantics and supplies it.
- Abstention is a valid engine result and must not be replaced by a guessed selection.
- Every displayed forecast includes its model/version and issue timestamp.
- If evidence is stale, incomplete or unavailable, show that condition beside the forecast.

### E. Command Centre

```text
┌────────────────────────────────────┐
│ Command Centre                     │
│ [Describe the request...........]  │
│                                    │
│ Example: today's fixtures in ...   │
│ [Parse request]                    │
├────────────────────────────────────┤
│ Review request before execution    │
│ Date + timezone                    │
│ Competition                        │
│ Fixture IDs                        │
│ Requested markets                  │
│ Unsupported / ambiguous items      │
│                                    │
│ [Edit]             [Confirm]       │
├────────────────────────────────────┤
│ Request status / result history    │
└────────────────────────────────────┘
```

Command lifecycle:
1. Parse text into a structured request; parsing alone performs no forecast.
2. Show all resolved filters and stable fixture/market identities.
3. Highlight ambiguity, unsupported markets and missing required values.
4. Require clarification or explicit confirmation before execution.
5. Submit with an idempotency key; display queued/running/completed/failed/abstained status.
6. Preserve the original command and resolved request in request history.

A command never grants permission to place a bet, move money, or invoke an external financial transaction.

### F. Multi-Match Builder

```text
┌────────────────────────────────────┐
│ Multi-Match Builder                │
│ Selected legs                      │
│ 1. Fixture · market · status       │
│ 2. Fixture · market · status       │
│                                    │
│ Validation                         │
│ ✓ Supported settlement             │
│ ! Missing price / correlation data │
│                                    │
│ Server calculation status         │
│ [Validate selection]               │
└────────────────────────────────────┘
```

- Users add/remove every leg explicitly.
- Reject unsupported markets, incompatible settlement definitions and ineligible forecasts with a reason.
- Combined price/probability/expected-value calculations are server-owned.
- Do not imply independence between legs. If correlation inputs or methodology are unavailable, withhold combined probability and state why.
- This is an analysis tool, not a bet-placement interface.

### G. Performance Centre

Required controls: time window, market, model version and competition.

Required measures: issued forecasts, eligible forecasts, settled forecasts, voids, missing outcomes, exclusions, sample size, calibration and outcome breakdown. Every rate shows its numerator and denominator. Different report products are not pooled into one accuracy number unless their inclusion rules are explicitly defined and disclosed.

## 3. Shared interaction and state contract

| State | Required behaviour |
|---|---|
| Loading | Show progress and retain the user's current filters/selection. Prevent duplicate submission. |
| Empty | Explain why no results exist and offer a relevant filter reset; do not invent content. |
| Error | Show a stable error category and retry path; preserve the request for safe retry. |
| Stale data | Display source timestamp and stale warning; do not present stale data as current. |
| Offline | Keep read-only cached material clearly labelled with its original timestamp; disable unsupported live actions. |
| Permission denied | Explain the missing permission without leaking protected data. |
| Research-only | Label clearly and block production-serving presentation/action. |
| Abstained | Display the engine's abstention reason and do not manufacture a pick. |
| Completed/live fixture | Disable pre-match forecast submission. |

Accessibility requirements:
- All status meanings use text and not colour alone.
- Controls have visible focus, descriptive labels and screen-reader names.
- Touch targets and spacing are usable on small Android screens.
- Forms expose validation beside the relevant field.
- Navigation order follows visual order; dialogs return focus to the invoking control.

## 4. UX-1 acceptance checklist

- [ ] Confirm primary navigation and terminology with the product owner.
- [ ] Confirm timezone and fixture-status behaviour.
- [ ] Review all seven screen flows and their empty/error states.
- [ ] Confirm market-readiness labels match the engine's market catalogue.
- [ ] Confirm no client-side prediction or combined-probability logic is specified.
- [ ] Confirm command parsing requires a visible preview and confirmation.
- [ ] Confirm performance metrics always expose denominators and exclusions.
- [ ] Convert approved flows into visual design tokens and an interactive prototype.

**Completion rule:** UX-1 is complete only after the navigation, terminology, screen inventory, happy paths, empty/error states and permission boundaries are reviewed and accepted. This document alone is not proof of visual design or user testing.
