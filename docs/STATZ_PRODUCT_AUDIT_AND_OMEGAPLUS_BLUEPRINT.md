# OMEGAPLUS — Complete Statz-Informed Product Audit and Application Blueprint

**Audit date:** 2026-12-16  
**Reference:** Public Statz football website, published product documentation, and public iOS/Android store descriptions.  
**Status:** Product blueprint; not a claim that every private app screen or interaction has been inspected.

## 1. Audit method and confidence labels

This audit separates what Statz publicly documents from what must be inferred for a complete OMEGAPLUS product. It uses the public Statz football home, fixtures guide, Assistant guide, tips record, football tool pages and public app-store descriptions. The public iOS listing describes a three-tab mobile app (Tips, Assistant, full site); the Android listing describes football tips, stats, profiles, projections, bet-building tools and team alerts. Public documentation describes fixtures, lineups, match analysis, team/player profiles, stats, projections, betting research tools, competition hubs and editorial previews.

Labels used below:
- **Verified** — directly described on a public Statz page, official guide or official app-store listing.
- **Inferred** — a necessary interaction or screen detail implied by the published feature, but not fully documented publicly.
- **OMEGAPLUS design decision** — the proposed implementation for our own product, not a claim about Statz internals.

Public evidence does not expose every authenticated, subscription, notification-preference or error-state screen. Those areas are explicitly treated as inferred product requirements until independently inspected.

## 2. Reference product map

### A. Mobile app navigation and global shell

1. **Tips tab — Verified.** Daily football tips and public settled record, with price, stake, outcomes and performance history.
2. **Assistant tab — Verified.** Conversational research surface; answers can include the model's reasoning evidence, statistics and a selection/price card.
3. **Full site tab — Verified.** Access to the wider Statz web product inside the mobile app.
4. **Sport switcher — Verified for Statz multi-sport app.** OMEGAPLUS will not reproduce non-football sport switching.
5. **Account/profile, subscription and app settings — Partially verified.** Store descriptions confirm account/subscription plans; exact screen composition and full settings flows are not public.
6. **Notification preferences — Verified at capability level.** Users can opt into alerts for selected sports/teams, tips, results and fixtures; detailed preference screens are inferred.
7. **Persistent Assistant history — Verified in the public app listing/changelog.** Conversation history and contextual cards are part of the experience.
8. **Responsive navigation, global search and page transitions — Verified at capability level; detailed states inferred.**

### B. Matchday and fixture discovery

1. **Fixtures landing page — Verified.** Defaults to the current date and presents upcoming/recently finished matches.
2. **Date navigation — Verified.** Previous/next day, date picker and reset-to-today.
3. **Status tabs — Verified.** All, Upcoming and Finished, with per-tab counts. Live status is shown through live indicators/data where available.
4. **Competition filtering — Verified.** Filter by league/competition; fixture groups are organized by competition.
5. **Fixture cards — Verified.** Show fixture identity and data availability indicators.
6. **Data readiness indicators — Verified.** Predicted lineups, confirmed lineups and model projections are distinct states; predicted is not the same as confirmed.
7. **Fixture-to-match navigation — Verified.** Selecting a fixture opens its H2H/match page.
8. **Search, favourite competition/team shortcuts, pagination/load-more and empty/error states — Inferred where not specified in public guide.**

### C. Match Centre / H2H page

1. **Match overview — Verified at capability level.** Fixture identity and contextual match narrative.
2. **Recent team form — Verified.** Last-five form is described in the H2H guide.
3. **Historical head-to-head — Verified at capability level.** Match page includes H2H/history context.
4. **Team statistics — Verified.** Team-level performance and stat comparisons.
5. **Player statistics — Verified.** Player-level history and performance.
6. **Projections — Verified.** Match and player projections; model output can be refreshed when confirmed lineups arrive.
7. **Lineups — Verified.** Predicted and confirmed starting XIs, formation and player-level context.
8. **Bet builder entry point — Verified.** Match context can feed same-game/player/team selection tools.
9. **Match narrative / preview — Verified.** Editorial and model-supported match context.
10. **Live match state, event timeline, substitutions, injuries, suspended players and source-quality notices — Inferred/conditional.** Implement only when reliable live/event feeds exist.

### D. Team, player and competition research

1. **Team profile — Verified.** Season statistics, recent form, results and leaders.
2. **Player profile — Verified.** Season statistics, recent form, hit rates and leaders/role context.
3. **Competition hub — Verified.** Standings, fixtures, leaders, team/player statistics and trend views.
4. **Stat tables — Verified.** Large team/player statistical tables, filterable by competition and time span.
5. **Stat-specific club pages — Verified.** Dedicated pages for individual team statistics.
6. **Hit-rate analysis — Verified.** Player hit rates against selected thresholds over chosen spans, with match-by-match history.
7. **Player comparison — Verified at platform level through public football/FPL feature descriptions; exact general-football comparison UI is partially inferred.**
8. **Power rankings and leaders — Verified.** Competition-level rankings and statistical leaderboards.
9. **Search across players, teams and leagues — Verified at capability level.** Exact ranking and result states inferred.

### E. Projections and analytical tools

1. **Fixture projections — Verified.** Match outcome probabilities and projected goals; additional market projections described across the platform.
2. **Player projections — Verified.** Shots, shots on target, fouls, tackles, cards and related player metrics.
3. **Market-vs-model edge — Verified.** Projection compared with bookmaker-implied probability/price.
4. **Player prop hub — Verified.** Ranked player prop opportunities with hit rates and odds context.
5. **Form edges — Verified.** Recent-form signals compared with market price.
6. **Player ratings — Verified.** Rating surface is listed among Statz football capabilities.
7. **Card risk — Verified.** Dedicated card-risk analytical feature is listed.
8. **Referee statistics — Verified.** Referee tendencies including cards, fouls and penalties are listed.
9. **Match simulator — Verified.** Listed as a football feature; detailed interaction mechanics are not fully documented.
10. **Stat Finder — Verified.** Free-form statistical question/search tool.
11. **Top 10 projection boards — Verified.** Ranked projected outcomes/player metrics.
12. **Outright markets, FPL/DFS and fantasy planners — Verified for Statz, but excluded from the initial OMEGAPLUS football-prediction-engine scope.** Revisit only as a separate product decision.

### F. Betting research workflows

1. **Daily tips — Verified.** Published before kick-off and retained in a settled public record.
2. **Bet Builder — Verified.** Builds same-match combinations from player/team statistics and prices.
3. **Team Bet Builder — Verified.** Dedicated team-market combination workflow.
4. **Same Game Parlay — Verified.** Multiple related selections from one match.
5. **Acca Builder — Verified.** Filters candidate legs by date, competition, venue, form and odds; computes combined price.
6. **Daily Acca / ready-made slips — Verified.** Published multi-match suggestions.
7. **Bet Builder tips — Verified.** Ready-made combinations with leg-level reasoning.
8. **Player props — Verified.** Individual player markets and hit-rate evidence.
9. **Bookmaker price comparison and external hand-off — Verified at capability level.** Statz describes odds for information and opening bookmaker destinations rather than processing bets.
10. **Settlement and performance record — Verified.** Wins, losses, voids, withdrawn tips, ROI and stake accounting are retained publicly.

### G. Editorial, assistance and engagement

1. **Newsroom / match previews — Verified.** Preview/report coverage for fixtures and broader football analysis.
2. **AI Assistant — Verified.** Preset prompts and natural-language queries; slash-prefixed command shortcuts are documented.
3. **Assistant answer cards — Verified at capability level.** Answers surface teams, players, projections, stats and selection details; linked entities open their profiles.
4. **Conversation history — Verified.** Persistent history is described in app listing.
5. **Saved teams/players/competitions and alerts — Partially verified.** Team-specific alerts and followed-team notifications are documented; saved/favourite UI details are inferred.
6. **Shareable tips/cards — Verified at capability level in public app descriptions.**
7. **Subscription, upgrade, trial and billing management — Verified at capability level.** Exact account screens and payment error states inferred.

## 3. OMEGAPLUS product architecture

OMEGAPLUS should adopt the coherent research journey, not copy Statz branding, assets, wording or prediction outputs.

### Primary navigation

**Desktop:** persistent left navigation with Overview, Matchday, Tips & Performance, Competitions, Teams, Players, Projections, Research Tools, Assistant, Newsroom, Saved, Notifications and Account.  
**Mobile:** compact bottom navigation for Matchday, Tips, Assistant, Saved and Account; secondary pages open from an organized More/Explore surface. A mobile drawer remains available for full navigation.

### Screen catalogue

| Area | Required OMEGAPLUS screens | Core interactions |
|---|---|---|
| Home | Matchday dashboard, today's strongest research, live/finished summary, system health | Date jump, competition shortcuts, open match, saved filters |
| Tips | Daily picks, pick detail, settled record, performance summary | Filter by date/competition/market/status; inspect evidence; view settlement |
| Fixtures | Calendar, all/upcoming/live/finished, competition group, fixture detail | Search, date picker, competition/country/status filters, follow/save |
| Match Centre | Overview, form, H2H, team stats, player stats, projections, lineups, preview, event timeline | Tabs, period filters, player/team drilldown, lineup status and freshness |
| Teams | Team directory, team profile, season stats, form, fixtures/results, home/away splits, player roster | Search, compare, follow, select competition/season |
| Players | Player directory, profile, stat history, hit rates, projections, comparison | Search, market/threshold/span filters, team/competition drilldown |
| Competitions | Competition directory, hub, table, fixtures, leaders, team rankings, trends | Season switch, rounds, stat categories, club drilldown |
| Projections | Match projections, player projections, form edges, top-ranked opportunities, ratings/card risk | Market, competition, date, odds and confidence filters |
| Research tools | Stat Finder, match simulator, player/team comparison, referee analysis | Query builder, scenario inputs, compare outputs, export evidence |
| Builders | Match Bet Builder, Team Builder, Same-Game Builder, Acca Builder, daily slip review | Add/remove/reorder legs, correlation checks, price/probability/combined odds display |
| Assistant | New chat, prompt suggestions, conversation history, answer detail | Natural-language query, command shortcuts, open entity cards, save/share answer |
| Newsroom | Match previews, reports, competition analysis, team news | Search, filters, link article to fixture/team/player |
| Saved | Followed teams, players, competitions, saved fixtures, saved research | Organize, remove, configure alerts |
| Notifications | Inbox, fixture alerts, lineup alerts, result/settlement alerts, delivery preferences | Read/unread, category toggles, quiet hours, deep links |
| Account | Profile, preferences, subscription, security/session, privacy/data export | Edit profile, manage plan, sign out, manage consent |

**Scope exclusions:** non-football sports, FPL team planning, fantasy/DFS optimizers and bookmaker account/bet placement. They are not part of the current OMEGAPLUS engine brief.

## 4. OMEGAPLUS-specific model and evidence boundaries

1. **OMEGAPLUS is the sole production prediction authority.** Statz predictions, probabilities, prices, picks, rankings, model outputs or data-derived recommendations must never be ingested as OMEGAPLUS model inputs or override production selections.
2. **Design inspiration is not data integration.** Use interaction patterns and analytical feature ideas only. Do not copy proprietary text, images, source code, visual assets or brand identity.
3. **Independent data providers are evidence sources, not prediction authorities.** They may supply permitted fixture, result, lineup, event, statistic, team-news or odds observations only under OMEGAPLUS's approved provider registry, licence, provenance, freshness and reconciliation gates.
4. **Separate observed facts from model outputs.** Every metric must identify source, timestamp, competition/season, sample size and status (verified, stale, unavailable, disputed or estimated).
5. **Never invent missing data.** Use explicit unavailable/abstain states. Predicted lineups must never be styled as confirmed.
6. **Probability, confidence and value are distinct.** Probability is the model's event estimate; confidence expresses reliability/uncertainty under calibration; value compares probability with an independently sourced price after margin treatment. Do not conflate them.
7. **Prediction publication is immutable and auditable.** Preserve pre-kickoff publication time, model version, input snapshot references, market, probability/confidence, source provenance and later settlement. Corrections are append-only and visible.
8. **Responsible-use controls.** OMEGAPLUS provides research and informational analysis only. It does not place bets, hold funds or promise outcomes. Show risk and uncertainty clearly.

## 5. Shared interaction and state requirements

Every data-driven screen must implement:
- Loading/skeleton, empty, unavailable, stale, partial, error, permission-denied and success states.
- Last-updated timestamp and source/provenance details where data is displayed.
- Filter state that survives navigation where appropriate; clear-all and reset-to-default actions.
- Search with no-results and ambiguous-results handling.
- Keyboard/focus semantics, screen-reader labels, touch targets and responsive layouts.
- Deep links between fixture, match, team, player, competition, tip and article records.
- Pagination or incremental loading for long lists; stable sorting and deterministic ordering.
- Refresh behaviour that does not erase a valid last-known snapshot or silently present stale data as live.
- Clear distinction between draft research, prepared requests, published predictions and settled outcomes.

## 6. Implementation sequence and acceptance gates

### Phase 1 — Product shell and matchday foundation
Complete the original visual system, responsive navigation, global search, matchday dashboard, fixture date/status/competition navigation, grouped fixture cards, data-readiness badges and Match Centre navigation. Replace sample records only after a verified fixture provider is approved.

**Acceptance:** all navigation routes work on narrow and wide screens; all fixture states are explicit; no fictional record appears as verified; browser tests cover all controls.

### Phase 2 — Match Centre and profiles
Build full Match Centre tabs, team profiles, player profiles and competition hubs using typed source-backed read models.

**Acceptance:** all displayed statistics have source, timestamp, sample span and data status; missing lineups/stats remain unavailable; entity drilldowns and date/season filters work.

### Phase 3 — Projection and research suite
Build OMEGAPLUS-owned projection pages, hit-rate analysis, form edges, player projections, ratings/card-risk research, referee analysis, Stat Finder and match simulator.

**Acceptance:** every prediction comes only from the OMEGAPLUS engine; calibration and uncertainty are visible; research tools are deterministic and testable; external model predictions are rejected at integration boundaries.

### Phase 4 — Tips and transparent performance
Build daily tips, tip detail, settled history, void/withdrawal handling, daily and cumulative metrics and immutable publication evidence.

**Acceptance:** published tips cannot be silently edited/deleted; settlements are evidence-backed; ROI/accuracy definitions and denominators are explicit; pre-kickoff publication is enforced.

### Phase 5 — Builders and price research
Build match/team/same-game builders and accumulator research with correlation-aware combined probabilities and independently verified prices.

**Acceptance:** no invalid or duplicated legs; correlated events are not treated as independent; combined probability and price calculations are tested; no bookmaker execution or account credentials.

### Phase 6 — Assistant, newsroom and saved workspace
Build the OMEGAPLUS Assistant with persistent conversation history, structured answer cards and entity links; newsroom; saved entities; alert preferences and notifications.

**Acceptance:** assistant responses cite OMEGAPLUS-owned model outputs and approved evidence; chat history is user-scoped; notifications deep-link to the correct entity and respect user preferences.

### Phase 7 — Account, production hardening and release
Complete account/profile, access control, privacy, subscription only if approved, monitoring, audit trails, security, accessibility and full device QA.

**Acceptance:** authentication and authorization tests pass; production data boundaries are enforced server-side; mobile/desktop regression suite passes; deployment/rollback and incident procedures are documented.

## 7. Current implementation gap (based on repository inspection)

The current prototype contains Overview, Fixtures, Prediction Centre, Multi-Match Builder, Request History and Command Centre. PR #430 adds a first design layer: indigo/light workspace styling, matchday date/status controls, grouped fixture rows and Overview/Statistics/Projections/Lineups tabs. It does **not** yet implement the complete catalogue above.

The current fixture catalogue is illustrative and unverified. The prototype has no live fixture feed, team/player/competition directory, real statistics, lineups, OMEGAPLUS forecast endpoint, bookmaker price integration, assistant backend, newsroom, saved entities, notifications or production account flow. The existing Prediction Centre and builder are research-only interfaces. These are known gaps, not completed features.

## 8. Audit sources

- Statz football home and public feature index: https://statz.ai/
- Statz About / football product overview: https://statz.ai/about
- Statz Fixtures guide: https://statz.ai/about/how-to-use-statz-fixtures-page
- Statz Assistant guide: https://statz.ai/about/how-to-use-statz-gpt-assistant
- Statz football tips and settled record: https://statz.ai/tips
- Statz Acca Builder: https://statz.ai/acca
- Statz Player Props: https://statz.ai/projections/player-props
- Statz Team Bet Builder: https://statz.ai/team-bet-builder-tool
- Statz Bet Builder tips: https://statz.ai/betting/bet-builder-tips
- Statz Daily Acca: https://statz.ai/betting/daily-acca
- Statz iOS app listing: https://apps.apple.com/om/app/statz-assistant/id6771147186
- Statz Android app listing: https://play.google.com/store/apps/details?id=ai.statz.mobile

The public sources establish the listed capabilities; they do not prove access to every private or authenticated app state. The blueprint therefore marks unexposed interaction details as inferred rather than claiming a complete reverse-engineering of Statz's proprietary application.
