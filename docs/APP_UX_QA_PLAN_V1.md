# OMEGAPLUS Application Prototype QA Plan v1

**Target:** `prototypes/app-ux-v1/index.html`  
**Status:** Static review completed; browser/device execution not yet performed.  
**Purpose:** Define repeatable checks before UX-3 is accepted.

## 1. Test boundary

This prototype is a standalone HTML/CSS/JavaScript demonstration. It has no backend, authentication, persistent storage, live fixtures, or live prediction connection. Tests must not treat synthetic fixture values as production data.

## 2. Core workflow test cases

| ID | Area | Action | Expected result | Status |
|---|---|---|---|---|
| UXQ-001 | Initial load | Open the prototype | Home is visible; other pages are hidden | Code-inspected |
| UXQ-002 | Desktop navigation | Select each sidebar item | Corresponding page becomes visible and active item updates | Code-inspected |
| UXQ-003 | Mobile navigation | Use each bottom navigation item at narrow width | Correct page opens and active item updates | Code-inspected |
| UXQ-004 | Home to fixtures | Select View fixtures | Fixtures page opens | Code-inspected |
| UXQ-005 | Home to prediction | Open each fixture card | Prediction detail shows selected fixture metadata | Code-inspected |
| UXQ-006 | Fixture search | Search for a team name | Matching fixtures remain; non-matches are removed | Code-inspected |
| UXQ-007 | Competition filter | Select a competition | Only fixtures in that competition remain | Code-inspected |
| UXQ-008 | Status filter | Select Scheduled | Fixture list should filter by status | **Defect: control is not wired** |
| UXQ-009 | Builder selection | Select and deselect fixtures | Selected count and selected list stay synchronized | Code-inspected |
| UXQ-010 | Command preview | Submit blank text for preview | Confirmation remains disabled | Code-inspected |
| UXQ-011 | Command preview | Enter text and preview | Escaped request text appears; confirmation becomes available | Code-inspected |
| UXQ-012 | Command confirmation | Confirm a previewed request | Local acknowledgement appears; no network request occurs | Code-inspected |
| UXQ-013 | Demo-data boundary | Inspect all prototype screens | Synthetic data is visibly identified; no live result is implied | Code-inspected |
| UXQ-014 | Performance | Open Performance Centre | No invented performance metrics are displayed | Code-inspected |

## 3. Static review findings

### Defects to resolve

1. **Status filter is inert.** The status select exists in the fixture UI but is not read by the filtering function and has no change listener.
2. **Mobile secondary navigation is incomplete.** The bottom navigation exposes Home, Fixtures, Predictions, Command, and Settings. Multi-Match Builder, Research Reports, and Performance are not directly reachable on mobile; the Settings item is labelled More but opens Settings rather than a secondary destination hub.

### Validation still required

- Run the prototype in a real browser at narrow mobile, tablet, and desktop widths.
- Verify no horizontal overflow at 320 px viewport width.
- Verify keyboard-only navigation and visible focus.
- Verify screen-reader labels and announcements for page changes and dynamic result updates.
- Test command text containing HTML-like input and confirm it is rendered as text, not markup.
- Test repeated fixture selection and deselection.
- Test browser console for errors.
- Check text and control contrast against WCAG 2.2 AA.
- Verify touch targets and text scaling on Android.

## 4. Acceptance gate

UX-3 is not accepted until:
- All core workflow cases pass in a browser.
- Both defects above are fixed and retested.
- Mobile users can reach every intended destination.
- Keyboard and screen-reader checks are completed.
- Demo-data labelling remains unambiguous.
- A test record identifies browser, viewport, device, date, and outcome.

## 5. Production integration is out of scope

Passing this prototype QA plan does not approve production API integration. Production work still requires stable versioned API contracts, authentication/authorization decisions, request idempotency, service health and error semantics, model/market readiness states, provenance fields, and operational monitoring.
