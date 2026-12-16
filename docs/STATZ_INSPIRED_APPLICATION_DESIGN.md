# OMEGAPLUS Football Intelligence UI — Statz-inspired design implementation

## Design intent
Build an original football intelligence workspace informed by Statz's information architecture: matchday navigation, grouped fixture discovery, status filters, a focused match centre, separate statistics/projections/lineups surfaces, readable forecast interpretation and performance review. This is a design-pattern study, not a visual or source-code copy.

## System-wide experience
- Indigo-led identity, high-contrast light workspace, persistent dark navigation rail and responsive mobile layout.
- Matchday date navigation and All / Upcoming / Live / Finished filters.
- Fixture lists grouped by match date and competition.
- Match Centre tabs for Overview, Statistics, Projections and Lineups.
- Prediction Centre retains validated OMEGAPLUS forecast/result contracts and distinguishes probability from confidence.
- Builder, request history and evaluation dashboard retain their existing independent functions.

## Data and model boundaries
- Existing local fixtures are illustrative only and remain visibly identified as sample/unverified.
- Statistics, lineups and projections show explicit unavailable states when source-backed records are absent.
- No Statz predictions, probabilities, odds, rankings or proprietary assets are copied into OMEGAPLUS.
- External football applications remain research references only; they are not production forecast inputs.
- The OMEGAPLUS engine remains authoritative. No external provider can set or override an OMEGAPLUS selection.
- No live fixture feed, forecast endpoint, authentication or production deployment is added by this UI change.

## Interaction and accessibility
- Date controls update the existing fixture date filter.
- Status tabs update the existing status filter and expose pressed state.
- Match Centre tabs expose selected state and never fabricate statistics, projections or lineups.
- Keyboard focus visibility and narrow-screen layouts are retained.

## Validation
Run `node --test tests/app-prototype/*.test.js`. GitHub Actions may be unavailable if the repository's monthly Actions minutes have been exhausted; that does not constitute a passing test result.