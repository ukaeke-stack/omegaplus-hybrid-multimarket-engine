/* OMEGAPLUS full football intelligence workspace.
 * Original implementation inspired by publicly documented football research workflows.
 * This UI never consumes third-party prediction outputs and never invents missing records.
 */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const safe = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const navGroups = [
    {label:"MATCHDAY",items:[["matchday","Matchday","◷"],["tips","Tips & Results","✳"],["competitions","Competitions","▦"]]},
    {label:"RESEARCH",items:[["teams","Teams","⌂"],["players","Players","♙"],["projections","Projections","⌁"],["builders","Bet Builders","▤"],["research","Research Tools","⌕"],["history","Request History","◫"]]},
    {label:"ENGAGEMENT",items:[["assistant","OMEGAPLUS Assistant","✧"],["newsroom","Newsroom","▤"],["saved","Saved Workspace","☆"],["notifications","Notifications","♧"],["command","Command Centre","⌘"],["account","Account & Settings","⚙"]]},
    {label:"ADMINISTRATION",items:[["admin","Admin Control Centre","▣"]]}
  ];
  const titles = {
    matchday:"Matchday",tips:"Tips & Results",competitions:"Competitions",teams:"Team Directory",
    players:"Player Directory",projections:"Projections",builders:"Bet Builders",research:"Research Tools",
    assistant:"OMEGAPLUS Assistant",newsroom:"Newsroom",saved:"Saved Workspace",
    notifications:"Notifications",history:"Request History",command:"Command Centre",account:"Account & Settings",admin:"Admin Control Centre"
  };
  let current = "matchday";
  let selectedMatchdayDate = "";
  let assistantHistory = [];
  try { assistantHistory = JSON.parse(sessionStorage.getItem("omegaplus.assistant.history.v1") || "[]"); if (!Array.isArray(assistantHistory)) assistantHistory = []; } catch (_) { assistantHistory = []; }
  let alertPrefs = {};
  try { alertPrefs = JSON.parse(sessionStorage.getItem("omegaplus.alert-prefs.v1") || "{}") || {}; } catch (_) { alertPrefs = {}; }

  function emptyState(title, body, meta) {
    return '<div class="ow-empty"><span class="ow-empty-icon">⌁</span><b>' + safe(title) + '</b><p>' + safe(body) + '</p><small>' + safe(meta || "DATA STATUS · NOT CONNECTED") + '</small></div>';
  }
  function stat(label, value, note) {
    return '<article class="ow-stat"><span>' + safe(label) + '</span><b>' + safe(value) + '</b><small>' + safe(note) + '</small></article>';
  }
  function panel(title, subtitle, body, action) {
    return '<section class="ow-panel"><header class="ow-panel-head"><div><h2>' + safe(title) + '</h2><p>' + safe(subtitle) + '</p></div>' + (action || '') + '</header>' + body + '</section>';
  }
  function filterBar(placeholder, extra) {
    return '<div class="ow-filterbar"><label class="ow-search"><span>⌕</span><input type="search" data-workspace-search placeholder="' + safe(placeholder) + '" aria-label="' + safe(placeholder) + '"></label>' + (extra || '') + '</div>';
  }
  function action(label, actionName, style) {
    return '<button type="button" class="ow-button ' + (style || "secondary") + '" data-workspace-action="' + safe(actionName) + '">' + safe(label) + '</button>';
  }
  function hero(kicker, title, description, right) {
    return '<div class="ow-hero"><div><span class="ow-kicker">' + safe(kicker) + '</span><h1>' + safe(title) + '</h1><p>' + safe(description) + '</p></div>' + (right || '') + '</div>';
  }
  function sourceBanner() {
    return '<div class="ow-source-banner"><b>Provider connection required</b><span>Live fixtures, verified statistics, lineups, odds and production forecasts are not connected to this prototype. Missing data is shown as unavailable, not estimated.</span></div>';
  }
  function lagosDateInputValue(date = new Date()) {
    const parts = new Intl.DateTimeFormat("en-CA", {timeZone:"Africa/Lagos",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(date);
    const values = Object.fromEntries(parts.map((part) => [part.type, part.value]));
    return values.year + "-" + values.month + "-" + values.day;
  }
  function renderMatchday() {
    return hero("MATCHDAY INTELLIGENCE","Football matchday","Navigate the match calendar, monitor match status and open the full Match Centre.",action("Open fixture discovery","legacy-fixtures","primary")) +
      sourceBanner() +
      '<div class="ow-datebar"><button type="button" data-date-shift="-1" aria-label="Previous day">‹</button><input type="date" id="ow-date" aria-label="Matchday date"><button type="button" data-date-shift="1" aria-label="Next day">›</button><button type="button" data-date-today>Today</button><div class="ow-status-tabs" role="group" aria-label="Fixture status"><button class="active" type="button" aria-pressed="true" data-match-status="all">All</button><button type="button" aria-pressed="false" data-match-status="upcoming">Upcoming</button><button type="button" aria-pressed="false" data-match-status="live">Live</button><button type="button" aria-pressed="false" data-match-status="finished">Finished</button></div></div>' +
      '<div class="ow-stat-grid">' + stat("Scheduled fixtures","—","Awaiting verified feed") + stat("Live matches","—","Live event feed unavailable") + stat("Finished matches","—","Results provider unavailable") + stat("Competitions","—","Competition catalogue unavailable") + '</div>' +
      panel("Fixtures by competition","Fixtures will be grouped by competition after the verified fixture feed is configured.",filterBar("Search teams or competitions",'<select aria-label="Competition filter" disabled><option>All competitions</option></select>') + emptyState("No verified fixtures to display","The prototype's inherited sample fixtures are deliberately not promoted into this matchday screen. Connect an approved fixture source to populate the calendar.","FIXTURE PROVIDER · NOT CONFIGURED")) +
      '<div class="ow-two-col">' +
      panel("Match Centre","Open a match to inspect form, H2H, team/player statistics, projections and lineup status.",emptyState("Match Centre awaiting fixture data","Match Centre screens are built around verified fixture IDs. No fictional team or match record is shown.")) +
      panel("Matchday filters","Date, competition, country and match-status filters are reserved for provider-backed records.",'<div class="ow-filter-list"><label>Country<select disabled><option>All countries</option></select></label><label>Competition<select disabled><option>All competitions</option></select></label><label>Kick-off window<select disabled><option>All times · WAT</option></select></label></div>') +
      '</div>';
  }
  function readLocalPredictionEvents() {
    try {
      if (!window.OmegaPredictionRecordLedger || !window.localStorage) return {available:false,events:[],error:"Prediction ledger module or browser storage is unavailable."};
      return {available:true,events:window.OmegaPredictionRecordLedger.createStorageRepository(window.localStorage, "omegaplus.prediction-ledger.v1").list()};
    } catch (error) {
      return {available:false,events:[],error:error && error.message ? error.message : "Stored prediction ledger could not be validated."};
    }
  }
  function predictionAccuracy(records) {
    const outcomes=records.map((record)=>record.settlement).filter(Boolean);
    const wins=outcomes.filter((item)=>item.outcome==="won").length;
    const losses=outcomes.filter((item)=>item.outcome==="lost").length;
    const decided=wins+losses;
    return {wins,losses,voids:outcomes.filter((item)=>item.outcome==="void").length,decided,accuracy:decided?((wins/decided)*100).toFixed(1)+"%":"—"};
  }
  function predictionRecordsPanel(key) {
    const snapshot = readLocalPredictionEvents();
    const events = snapshot.events;
    if (!snapshot.available) return panel("Prediction ledger unavailable","The local ledger could not be read safely.",emptyState("Local records unavailable",snapshot.error,"LOCAL LEDGER · VALIDATION FAILED"));
    const publications = events.filter((event) => event.event_type === "selection_published");
    const settlements = events.filter((event) => event.event_type === "selection_settled");
    const latest = new Map();
    settlements.forEach((event) => latest.set(event.record_id, event));
    const records = publications.map((publication) => ({publication, settlement:latest.get(publication.record_id)}));
    const visible = key === "settled" || key === "performance" ? records.filter((record) => record.settlement) : records;
    const title = key === "settled" ? "Settled prediction record" : key === "performance" ? "Local prediction performance" : "Daily OMEGAPLUS picks";
    const description = key === "settled" ? "Local settlement events linked to their original publication records." : key === "performance" ? "Descriptive accuracy calculated only from this browser's local ledger. It is not server-verified." : "Selections recorded in this browser's local prediction ledger.";
    const metrics = predictionAccuracy(records);
    let body = '<div class="ow-source-banner"><b>LOCAL BROWSER RECORDS ONLY</b><span>These records are stored on this device. They are not server-confirmed, synchronized, tamper-resistant or production performance data.</span></div>';
    if (key === "performance") body += '<div class="ow-stat-grid">' + stat("Decided outcomes",String(metrics.decided),"Wins and losses · void excluded") + stat("Wins",String(metrics.wins),"Local settlement events") + stat("Losses",String(metrics.losses),"Local settlement events") + stat("Accuracy",metrics.accuracy,"Local-only · not independently verified") + '</div><div class="ow-note"><b>ROI is unavailable</b><span>Odds and stake records are not part of this ledger. No return figure is estimated.</span></div>';
    if (!visible.length) body += emptyState(key === "settled" ? "No locally recorded settlements" : key === "performance" ? "No settled selections to evaluate" : "No locally published picks", "No matching publication events exist in this browser's ledger. No external tips or reconstructed selections are displayed.", "BROWSER LOCAL STORAGE");
    else body += '<div class="ow-feature-grid">' + visible.map(({publication:p,settlement:s}) => {
      const evidence = (p.evidence || []).map((item) => '<small>Publication evidence: ' + safe(item.source) + ' · Captured ' + safe(item.captured_at) + ' · Ref: ' + safe(item.reference) + '</small>').join("");
      const settlementEvidence = s ? (s.evidence || []).map((item) => '<small>Settlement evidence: ' + safe(item.source) + ' · Captured ' + safe(item.captured_at) + ' · Ref: ' + safe(item.reference) + '</small>').join("") : "";
      const correction = s && s.supersedes_event_id ? '<small>Correction: supersedes ' + safe(s.supersedes_event_id) + ' · ' + safe(s.correction_reason) + '</small>' : "";
      return '<article><b>' + safe(p.home_team) + ' vs ' + safe(p.away_team) + '</b><small>' + safe(p.competition) + ' · ' + safe(p.market) + ' · ' + safe(p.selection) + '</small><small>Kickoff: ' + safe(p.kickoff_at) + ' · Confidence: ' + safe(p.confidence) + '%</small><small>Published: ' + safe(p.published_at) + ' · Model: ' + safe(p.model_version || "Not recorded") + '</small><small>Record: ' + safe(p.record_id) + (s ? ' · Settlement: ' + safe(s.outcome) + ' (' + safe(s.home_score) + '-' + safe(s.away_score) + ') · ' + safe(s.settled_at) : ' · Pending settlement') + '</small>' + evidence + settlementEvidence + correction + '</article>';
    }).join("") + '</div>';
    return panel(title, description, body);
  }
  function renderTips() {
    const snapshot = readLocalPredictionEvents();
    const events = snapshot.events;
    const published = events.filter((event) => event.event_type === "selection_published");
    const settled = events.filter((event) => event.event_type === "selection_settled");
    const records = published.map((publication) => ({publication,settlement:settled.filter((event)=>event.record_id===publication.record_id).slice(-1)[0] || null}));
    const metrics = predictionAccuracy(records);
    return hero("PREDICTION RECORD","Tips & Results","Review locally recorded OMEGAPLUS selections, inspect their evidence and track recorded settlements.") +
      '<div class="ow-source-banner"><b>'+(snapshot.available?"LOCAL BROWSER LEDGER":"LOCAL LEDGER UNAVAILABLE")+'</b><span>'+(snapshot.available?"Records are device-local and are not server-confirmed or synchronized.":"The local ledger could not be validated: "+safe(snapshot.error))+'</span></div>' +
      '<div class="ow-tabbar" role="tablist" aria-label="Prediction records"><button type="button" id="ow-tips-tab-daily" role="tab" aria-selected="true" aria-controls="ow-tips-panel" tabindex="0" class="active" data-local-tab="daily">Daily Picks</button><button type="button" id="ow-tips-tab-settled" role="tab" aria-selected="false" aria-controls="ow-tips-panel" tabindex="-1" data-local-tab="settled">Settled Record</button><button type="button" id="ow-tips-tab-performance" role="tab" aria-selected="false" aria-controls="ow-tips-panel" tabindex="-1" data-local-tab="performance">Performance</button></div>' +
      '<div id="ow-tips-panel" role="tabpanel" aria-labelledby="ow-tips-tab-daily" tabindex="0">' + predictionRecordsPanel("daily") + '</div>' +
      '<div class="ow-stat-grid" id="ow-tips-summary">' + stat("Published selections",snapshot.available?String(published.length):"—","Local ledger only") + stat("Settled selections",snapshot.available?String(records.filter((record)=>record.settlement).length):"—","Unique selections · local ledger") + stat("Accuracy",snapshot.available?metrics.accuracy:"—",snapshot.available?"Local-only · void excluded":"Ledger unavailable") + stat("Return / ROI","—","Requires verified odds and stake records") + '</div>';
  }
  function renderCompetitions() {
    return hero("COMPETITION CENTRE","Competitions","Explore league tables, fixtures, form, statistical leaders and season trends.") + sourceBanner() +
      filterBar("Search leagues, cups or countries") +
      panel("Competition directory","League and cup hubs will appear when the competition catalogue is connected.",emptyState("Competition catalogue unavailable","No current competition list is connected. Competition names and standings are not invented.")) +
      panel("Competition hub capabilities","Each competition hub will contain the season table, round fixtures, results, team form, player leaders and statistical trends.",'<div class="ow-feature-grid"><article><b>Standings</b><small>Points, goal difference and form</small></article><article><b>Fixtures & results</b><small>Rounds, dates and verified scores</small></article><article><b>Team leaders</b><small>Goals, defensive and performance metrics</small></article><article><b>Player leaders</b><small>Goals, assists and approved stat categories</small></article></div>');
  }
  function renderTeams() {
    return hero("TEAM RESEARCH","Team Directory","Search team profiles, compare form and inspect season, home/away and competition statistics.") + sourceBanner() +
      filterBar("Search a team name",'<select disabled aria-label="Competition"><option>All competitions</option></select>') +
      panel("Teams","Team cards will include competition, season, recent results and verified profile links.",emptyState("No verified team profiles","Team profiles require an approved team identity and statistics feed. No sample team is presented as a real club.")) +
      panel("Team profile layout","The full profile will include Overview, Fixtures, Results, Form, Season Statistics, Home/Away Splits and Squad.",'<div class="ow-feature-grid"><article><b>Overview</b><small>Club identity, competition and season</small></article><article><b>Form</b><small>Recent results and home/away form</small></article><article><b>Statistics</b><small>Goals, shots, xG and defensive metrics when sourced</small></article><article><b>Squad</b><small>Player profiles and availability status</small></article></div>');
  }
  function renderPlayers() {
    return hero("PLAYER RESEARCH","Player Directory","Explore player profiles, performance history, market hit rates and OMEGAPLUS-owned projections.") + sourceBanner() +
      filterBar("Search a player",'<select disabled aria-label="Position"><option>All positions</option></select>') +
      panel("Players","Player directory will be populated from the approved player identity and statistics sources.",emptyState("No verified player profiles","No player identity, appearance or performance feed is connected. Predicted player values are not fabricated.")) +
      panel("Player profile layout","Profiles will show season summary, recent form, match-by-match history, position-aware statistics, hit rates and independent OMEGAPLUS projections.",'<div class="ow-feature-grid"><article><b>Player overview</b><small>Team, position, appearances and minutes</small></article><article><b>Stat history</b><small>Match-by-match verified observations</small></article><article><b>Hit rates</b><small>Threshold, sample size and time window</small></article><article><b>Player projections</b><small>Model estimate, uncertainty and evidence</small></article></div>');
  }
  function renderProjections() {
    return hero("MODEL OUTPUTS","Projections","Inspect OMEGAPLUS match and player forecasts, uncertainty, model version and evidence.") + sourceBanner() +
      '<div class="ow-tabbar" role="tablist" aria-label="Projection categories"><button type="button" id="ow-projection-tab-matches" role="tab" aria-selected="true" aria-controls="ow-projection-panel" tabindex="0" class="active" data-projection-tab="matches">Match projections</button><button type="button" id="ow-projection-tab-players" role="tab" aria-selected="false" aria-controls="ow-projection-panel" tabindex="-1" data-projection-tab="players">Player projections</button><button type="button" id="ow-projection-tab-edges" role="tab" aria-selected="false" aria-controls="ow-projection-panel" tabindex="-1" data-projection-tab="edges">Form edges</button><button type="button" id="ow-projection-tab-ratings" role="tab" aria-selected="false" aria-controls="ow-projection-panel" tabindex="-1" data-projection-tab="ratings">Ratings & card risk</button></div>' +
      '<div id="ow-projection-panel" role="tabpanel" aria-labelledby="ow-projection-tab-matches" tabindex="0">' + panel("Match projections","Match outcome and goal-market estimates will be generated only by approved OMEGAPLUS model services.",emptyState("No OMEGAPLUS projections available","The forecast endpoint is not connected. Third-party predictions and model outputs are explicitly excluded from the production prediction path.","OMEGAPLUS MODEL · OFFLINE")) + '</div>' +
      '<div class="ow-note"><b>Model integrity</b><span>Probability, confidence and value are separate fields. A projection must include model version, input snapshot, timestamp, calibration status and abstention reason when applicable.</span></div>';
  }
  function renderBuilders() {
    return hero("COMBINATION RESEARCH","Bet Builders","Construct match, team, same-game and multi-match research combinations with transparent probability and price checks.") +
      sourceBanner() +
      '<div class="ow-tabbar"><button class="active" data-builder-tab="match">Match Builder</button><button data-builder-tab="team">Team Builder</button><button data-builder-tab="same-game">Same-Game Builder</button><button data-builder-tab="acca">Acca Builder</button></div>' +
      '<div id="ow-builder-panel">' + panel("Match Builder","Choose a verified fixture and inspect eligible markets.",emptyState("Builder is waiting for verified fixture data","No fixture catalogue, market prices or approved event data is connected. The existing Multi-Match Builder remains available for non-submittable research-set preparation.", "BUILDER DATA · NOT CONNECTED"), action("Open research-set builder","legacy-builder","primary")) + '</div>' +
      '<div class="ow-note"><b>No bet placement or fabricated prices</b><span>Combined probabilities must account for event correlation. Combined odds require current, independently sourced prices. This interface does not place bets or access bookmaker accounts.</span></div>';
  }
  function renderResearch() {
    return hero("ANALYTICAL TOOLKIT","Research Tools","Run evidence-led statistical queries, compare teams and players, inspect referees and simulate match scenarios.") + sourceBanner() +
      '<div class="ow-tool-grid">' +
      '<button data-research-tool="statfinder"><b>Stat Finder</b><small>Build a query across competitions, teams and players.</small><span>Open tool →</span></button>' +
      '<button data-research-tool="simulator"><b>Match Simulator</b><small>Explore scenario ranges using OMEGAPLUS model inputs.</small><span>Open tool →</span></button>' +
      '<button data-research-tool="hit-rates"><b>Player Hit Rates</b><small>Threshold frequency, sample size and match history.</small><span>Open tool →</span></button>' +
      '<button data-research-tool="referees"><b>Referee Analysis</b><small>Cards, fouls and penalty tendencies from sourced events.</small><span>Open tool →</span></button>' +
      '<button data-research-tool="form-edges"><b>Form Edges</b><small>Compare recent form with independent market prices.</small><span>Open tool →</span></button>' +
      '<button data-research-tool="comparison"><b>Team & Player Comparison</b><small>Side-by-side metrics with matching samples and spans.</small><span>Open tool →</span></button>' +
      '</div><div id="ow-research-tool-panel">' + emptyState("Choose a research tool","Each tool requires source-backed observations and explicit sample definitions. Select a tool above to inspect its input contract.") + '</div>';
  }
  function renderAssistant() {
    const history = assistantHistory.map((m) => '<article class="ow-chat-message ' + (m.role === "user" ? "user" : "system") + '"><b>' + (m.role === "user" ? "You" : "OMEGAPLUS") + '</b><p>' + safe(m.text) + '</p></article>').join("");
    return hero("RESEARCH ASSISTANT","OMEGAPLUS Assistant","Ask football research questions and navigate structured OMEGAPLUS evidence.") +
      '<div class="ow-assistant-layout"><section class="ow-panel ow-chat-panel"><header class="ow-panel-head"><div><h2>Research conversation</h2><p>Conversation history is stored in this browser session only.</p></div><button class="ow-button secondary" data-workspace-action="clear-chat">Clear history</button></header>' +
      '<div class="ow-chat-history" id="ow-chat-history">' + (history || emptyState("Start a research conversation","Try a prompt below. The assistant service is not yet connected; this interface will not invent an answer.")) + '</div>' +
      '<form id="ow-assistant-form" class="ow-chat-form"><label for="ow-assistant-input">Your question</label><textarea id="ow-assistant-input" rows="3" placeholder="Ask about a fixture, team, player or statistical pattern…"></textarea><button class="ow-button primary" type="submit">Send research query</button></form></section>' +
      '<aside class="ow-panel"><header class="ow-panel-head"><div><h2>Suggested prompts</h2><p>Structured research workflows</p></div></header><div class="ow-prompt-list"><button data-prompt="Compare the last five verified performances of the two teams.">Compare recent team form</button><button data-prompt="Show the source and sample size behind the selected player shots on target hit rate.">Inspect player hit rates</button><button data-prompt="Summarise the OMEGAPLUS model evidence and uncertainty for this fixture.">Explain a projection</button><button data-prompt="Find matches where the verified data is incomplete and explain why.">Find data gaps</button></div>' + sourceBanner() + '</aside></div>';
  }
  function renderNewsroom() {
    return hero("FOOTBALL INTELLIGENCE","Newsroom","Read match previews, competition analysis and verified team-news context linked to fixtures and profiles.") + sourceBanner() +
      '<div class="ow-tabbar"><button class="active" data-news-tab="all">All</button><button data-news-tab="previews">Match previews</button><button data-news-tab="analysis">Analysis</button><button data-news-tab="team-news">Team news</button></div>' +
      panel("Latest coverage","Editorial content will be published only when an approved newsroom workflow and source review are available.",emptyState("No newsroom articles available","No article feed is connected. The application will not generate fictitious headlines, quotes, injuries or team news.")) +
      panel("Article detail experience","Articles will link to related fixtures, competitions, teams and players, with publication time, author and source references.",'<div class="ow-feature-grid"><article><b>Match preview</b><small>Context, form and model evidence</small></article><article><b>Team news</b><small>Confirmed availability vs unconfirmed reports</small></article><article><b>Competition analysis</b><small>Standings, trends and statistical leaders</small></article><article><b>Source notes</b><small>Publication time and evidence links</small></article></div>');
  }
  function renderSaved() {
    return hero("PERSONAL WORKSPACE","Saved Workspace","Keep followed teams, players, competitions, fixtures and research close at hand.") +
      '<div class="ow-tabbar"><button class="active" data-saved-tab="all">All saved</button><button data-saved-tab="teams">Teams</button><button data-saved-tab="players">Players</button><button data-saved-tab="competitions">Competitions</button><button data-saved-tab="fixtures">Fixtures</button></div>' +
      panel("Saved entities","Saved records are user-scoped and will appear here after verified directories are connected.",emptyState("Nothing saved yet","Save actions will be available from verified team, player, competition and fixture profiles. No unverified sample records are added automatically.")) +
      panel("Research collections","Organise saved match research and revisit previous comparisons.",emptyState("No research collections","Collection storage and account sync are not connected. The current prototype does not claim cross-device persistence."));
  }
  function renderNotifications() {
    const rows = [["fixtures","Fixture reminders","Kick-off reminders for followed fixtures"],["lineups","Confirmed lineups","Notify when official starting lineups are published"],["results","Final results","Verified full-time results for followed teams"],["tips","OMEGAPLUS picks","New published selections and updates"],["settlements","Settled predictions","Verified win, loss or void settlements"],["news","Team news","Approved updates for followed teams"]];
    return hero("ALERT CENTRE","Notifications","Control match, lineup, result and OMEGAPLUS publication alerts.") +
      '<div class="ow-note"><b>Prototype limitation</b><span>These preferences are saved only in this browser session. Push delivery, email, SMS and account synchronisation are not connected.</span></div>' +
      panel("Notification preferences","Choose the categories you want enabled. No notification will be sent by this prototype.",'<div class="ow-preference-list">' + rows.map((r) => '<label class="ow-preference"><span><b>' + safe(r[1]) + '</b><small>' + safe(r[2]) + '</small></span><input type="checkbox" data-alert-pref="' + r[0] + '" ' + (alertPrefs[r[0]] ? "checked" : "") + '><i></i></label>').join("") + '</div><p class="ow-inline-status" id="ow-alert-status" role="status">Preferences are local to this session.</p>') +
      panel("Notification inbox","Published alerts will be listed with timestamps and deep links to the relevant match or profile.",emptyState("No notifications","There are no notification delivery records in this prototype."));
  }
  function renderAccount() {
    return hero("USER SETTINGS","Account & Settings","Manage profile preferences, security and product configuration.") +
      '<div class="ow-note"><b>Account services are not connected</b><span>This prototype has no authentication, billing, subscription, account profile API or session-security backend. Do not enter real passwords or payment details here.</span></div>' +
      '<div class="ow-two-col">' +
      panel("Profile preferences","Display preferences are not yet linked to an authenticated account.",'<form id="ow-profile-form" class="ow-form"><label>Display name<input type="text" placeholder="Profile name" disabled></label><label>Preferred timezone<select disabled><option>Africa/Lagos · WAT (UTC+1)</option></select></label><label>Preferred language<select disabled><option>English</option></select></label><button class="ow-button secondary" type="button" disabled>Save profile</button></form>') +
      panel("Security & subscription","Authentication, multi-factor security, subscription plans and billing must be implemented server-side.",'<div class="ow-setting-row"><span><b>Sign-in and sessions</b><small>Authentication service not connected</small></span><span class="ow-state">Unavailable</span></div><div class="ow-setting-row"><span><b>Subscription and billing</b><small>No payment provider connected</small></span><span class="ow-state">Unavailable</span></div><div class="ow-setting-row"><span><b>Privacy and data export</b><small>Account data service not connected</small></span><span class="ow-state">Unavailable</span></div>') +
      '</div>';
  }
  function renderAdmin() {
    const api = window.OmegaAdminApiClient ? window.OmegaAdminApiClient.snapshot() : {status:"client_unavailable",detail:"Admin API client is not loaded."};
    const apiLabels = {not_checked:"Not checked",not_configured:"Not configured",authenticated:"Authenticated",unauthenticated:"Not authenticated",permission_limited:"Permission limited",unavailable:"Unavailable",client_unavailable:"Client unavailable"};
    const areas = [
      ["Identity & access","Admin accounts, role assignments, MFA enforcement, session revocation and least-privilege policies.","AUTH SERVICE · NOT CONNECTED"],
      ["Users & moderation","Account search, verification, suspension, reinstatement, abuse review and user-data requests.","USER API · NOT CONNECTED"],
      ["Plans, billing & entitlements","Subscription catalogue, trials, renewals, payment reconciliation, refunds and entitlement overrides.","BILLING SERVICE · NOT CONNECTED"],
      ["Data providers & API credentials","Provider registry, credential references, rate limits, quotas, health checks and source provenance.","PROVIDER ADAPTERS · NOT CONFIGURED"],
      ["Collection & scheduling","Collector enablement, schedules, concurrency, retry limits, freshness thresholds and emergency pause controls.","COLLECTORS · DISABLED BY DEFAULT"],
      ["Models & release governance","Model registry, training runs, evaluation gates, champion/challenger comparison, staged rollout and rollback.","MODEL DEPLOYMENT · NOT CONNECTED"],
      ["Markets & prediction policy","Supported markets, settlement rules, confidence thresholds, abstention rules and publication limits.","POLICY SERVICE · NOT CONNECTED"],
      ["Performance & settlement","Prediction cohorts, verified results, correction history, calibration, accuracy and ROI evidence checks.","AUTHORITATIVE LEDGER · NOT CONNECTED"],
      ["Security & audit","Audit trail, privileged-action review, key rotation, access alerts, retention and incident controls.","SECURITY BACKEND · NOT CONNECTED"],
      ["Operations & recovery","Service health, logs, alerts, backups, restore drills, maintenance mode and recovery procedures.","OPERATIONS API · NOT CONNECTED"],
      ["Application configuration","Feature flags, environment settings, regional defaults, maintenance notices and release metadata.","CONFIGURATION API · NOT CONNECTED"]
    ];
    const cards = areas.map((item) => '<article class="ow-admin-card"><div class="ow-admin-card-top"><b>' + safe(item[0]) + '</b><span class="ow-state">' + safe(item[2]) + '</span></div><p>' + safe(item[1]) + '</p><small>Controls are unavailable until the authenticated admin API is implemented.</small></article>').join("");
    const roles = api.roles && Array.isArray(api.roles.roles) ? api.roles.roles : [];
    const assignments = api.assignments && Array.isArray(api.assignments.assignments) ? api.assignments.assignments : [];
    const events = api.audit && Array.isArray(api.audit.events) ? api.audit.events : [];
    const readOnlyPanel = api.status === "authenticated"
      ? panel("Authenticated read-only records","Data returned by the server for the configured account scope. No changes can be made from this view.",
          '<div class="ow-admin-read-grid"><section><b>Available roles</b><ul>' + (roles.length ? roles.map((role) => '<li>' + safe(String(role)) + '</li>').join("") : '<li>Unavailable or not permitted</li>') + '</ul></section>' +
          '<section><b>Role assignments · ' + assignments.length + '</b><ul>' + (assignments.length ? assignments.slice(0,8).map((item) => '<li><b>' + safe(String(item.subject_id || "Unknown subject")) + '</b> · ' + safe(String(item.role || "Unknown role")) + '</li>').join("") : '<li>No visible assignments or access denied</li>') + '</ul></section>' +
          '<section><b>Audit events · ' + events.length + '</b><ul>' + (events.length ? events.slice(0,8).map((item) => '<li><b>' + safe(String(item.action || "Event")) + '</b> · ' + safe(String(item.occurred_at_utc || "Timestamp unavailable")) + '</li>').join("") : '<li>No visible events or access denied</li>') + '</ul></section></div>')
      : "";
    return hero("RESTRICTED OPERATIONS","Admin Control Centre","Central administration for users, providers, model governance, security and application operations.") +
      '<section class="ow-admin-api-status" aria-live="polite"><div><b>Admin API connection</b><span id="ow-admin-api-state">' + safe(apiLabels[api.status] || api.status) + '</span></div><button type="button" class="ow-button secondary" data-workspace-action="admin-api-refresh">Check authenticated session</button><small id="ow-admin-api-detail">' + safe(api.detail) + '</small></section>' +
      '<div class="ow-admin-warning"><b>Read-only preview · no administrative writes are active</b><span>Authentication and account permissions are checked by the server when configured. Provider, model, billing and operational write services remain unavailable. This screen cannot change production settings.</span></div>' +
      readOnlyPanel +
      '<div class="ow-stat-grid">' +
      stat("Admin identity",api.session && api.session.subject_id ? safe(String(api.session.subject_id)) : "Not verified",api.session && api.session.account_id ? "Account scope " + safe(String(api.session.account_id)) + (api.session.step_up_verified ? " · step-up verified" : " · step-up not verified") : "Admin authentication service unavailable") +
      stat("Provider health","Unknown","No live health probes configured") +
      stat("Collectors","Disabled","No collector can be started here") +
      stat("Model release","Blocked","Deployment quality gates not connected") +
      '</div>' +
      panel("Administration modules","The planned control surface. Each module requires server-side permissions and audited APIs.",'<div class="ow-admin-grid">' + cards + '</div>') +
      '<div class="ow-two-col">' +
      panel("Global safety defaults","Target production defaults; values are descriptive until server-side policy enforcement exists.",'<div class="ow-setting-row"><span><b>Autonomous model research</b><small>Train and evaluate in isolated research environments</small></span><span class="ow-state">Policy required</span></div><div class="ow-setting-row"><span><b>Automatic production deployment</b><small>Only after all configured quality and rollback gates pass</small></span><span class="ow-state">Approval gate</span></div><div class="ow-setting-row"><span><b>External data collectors</b><small>Remain disabled until provider credentials and limits are approved</small></span><span class="ow-state">Disabled</span></div><div class="ow-setting-row"><span><b>Autonomous wagering</b><small>Placing bets or moving funds is outside system authorization</small></span><span class="ow-state">Prohibited</span></div>') +
      panel("Required platform foundations","These dependencies must be implemented before this console can control live services.",'<ul class="ow-admin-dependencies"><li>Authenticated administrator identity and MFA</li><li>Server-enforced roles and granular permissions</li><li>Central configuration service with secret references</li><li>Append-only audit events for every privileged action</li><li>Provider health, model registry and deployment APIs</li><li>Backup, restore verification and emergency rollback</li></ul>') +
      '</div>';
  }

  function renderHistory() {
    return hero("RESEARCH AUDIT","Request History","Inspect prepared research requests, lifecycle events and saved forecast results from this browser session.") +
      panel("Local request records","History remains local to this browser session; no server-side account history is connected.",emptyState("Open local request history","Prepared request records and their lifecycle timeline are available in the existing request-history screen. No request is submitted from that screen."),action("Open request history","legacy-history","primary"));
  }
  function renderCommand() {
    return hero("GUIDED NAVIGATION","Command Centre","Use the existing command interface to navigate the prototype and manage the local research set.") +
      panel("Prototype commands","Commands only affect local prototype navigation and session-scoped research data.",emptyState("Open command interface","The existing command interface is available in the legacy application shell. It does not connect to a live forecast service."),action("Open command interface","legacy-command","primary"));
  }
  const renderers = {matchday:renderMatchday,tips:renderTips,competitions:renderCompetitions,teams:renderTeams,players:renderPlayers,projections:renderProjections,builders:renderBuilders,research:renderResearch,history:renderHistory,command:renderCommand,assistant:renderAssistant,newsroom:renderNewsroom,saved:renderSaved,notifications:renderNotifications,account:renderAccount,admin:renderAdmin};

  function installNavigation() {
    const sidebar = document.querySelector(".sidebar");
    const anchor = sidebar && sidebar.querySelector(".sidebar-bottom");
    if (!sidebar || !anchor) return;
    const host = document.createElement("div");
    host.id = "ow-navigation";
    host.innerHTML = navGroups.map((g) => '<div class="nav-label ow-nav-label">' + safe(g.label) + '</div>' + g.items.map((item) => '<button type="button" class="nav-item ow-nav-item" data-workspace-view="' + item[0] + '"><span>' + item[2] + '</span>' + safe(item[1]) + '</button>').join("")).join("");
    sidebar.insertBefore(host, anchor);
    const content = document.querySelector(".content");
    const footer = content && content.querySelector("footer");
    const screen = document.createElement("section");
    screen.id = "workspace-screen";
    screen.className = "view";
    screen.setAttribute("aria-live", "polite");
    if (footer) content.insertBefore(screen, footer); else content.appendChild(screen);
    document.addEventListener("click", (event) => {
      const nav = event.target.closest("[data-workspace-view]");
      if (nav) {
        event.preventDefault();
        event.stopImmediatePropagation();
        show(nav.dataset.workspaceView);
      }
    }, true);
    document.addEventListener("click", handleActions);
    document.addEventListener("change", handleChanges);
    document.addEventListener("keydown", (event) => {
      const tab = event.target.closest("#workspace-screen [role=\"tab\"]");
      if (!tab) return;
      const tabs = Array.from(tab.parentElement.querySelectorAll("[role=\"tab\"]"));
      const index = tabs.indexOf(tab);
      let next = null;
      if (event.key === "ArrowRight") next = tabs[(index + 1) % tabs.length];
      else if (event.key === "ArrowLeft") next = tabs[(index - 1 + tabs.length) % tabs.length];
      else if (event.key === "Home") next = tabs[0];
      else if (event.key === "End") next = tabs[tabs.length - 1];
      if (next) { event.preventDefault(); next.focus(); next.click(); }
    });
    document.addEventListener("submit", handleSubmit);
    document.addEventListener("click", handlePrompt);
    show("matchday");
  }
  function show(key) {
    if (!renderers[key]) return;
    current = key;
    document.querySelectorAll(".content > .view").forEach((el) => el.classList.toggle("active", el.id === "workspace-screen"));
    document.querySelectorAll(".sidebar .nav-item").forEach((el) => el.classList.toggle("active", el.dataset.workspaceView === key));
    const screen = $("workspace-screen");
    screen.innerHTML = renderers[key]();
    $("page-name").textContent = titles[key];
    const menu = $("menu-toggle");
    if (menu) { menu.setAttribute("aria-expanded", "false"); document.querySelector(".sidebar").classList.remove("open"); }
    window.scrollTo({top:0,behavior:"auto"});
    if (key === "matchday") {
      const input = $("ow-date");
      if (input) input.value = selectedMatchdayDate || (selectedMatchdayDate = lagosDateInputValue());
    }
  }
  function handleActions(event) {
    const actionEl = event.target.closest("[data-workspace-action]");
    if (actionEl) {
      const name = actionEl.dataset.workspaceAction;
      if (name === "legacy-fixtures" || name === "legacy-builder" || name === "legacy-history" || name === "legacy-command") {
        const view = name === "legacy-fixtures" ? "fixtures" : name === "legacy-builder" ? "builder" : name === "legacy-history" ? "history" : "command";
        if (typeof window.OmegaLegacyFixtureView?.showView === "function") {
          // Delegate every legacy handoff to the canonical navigator so view
          // visibility, active navigation, page title and view initialization stay in sync.
          window.OmegaLegacyFixtureView.showView(view);
        } else {
          document.querySelectorAll(".content > .view").forEach((el) => el.classList.toggle("active", el.id === "view-" + view));
          document.querySelectorAll(".sidebar .nav-item").forEach((el) => el.classList.toggle("active", el.dataset.view === view));
          $("page-name").textContent = view === "fixtures" ? "Fixtures" : view === "history" ? "Request History" : view === "command" ? "Command Centre" : "Multi-Match Builder";
          window.scrollTo({top:0,behavior:"auto"});
        }
      } else if (name === "admin-api-refresh") {
        const button = actionEl;
        button.disabled = true;
        button.textContent = "Checking…";
        if (window.OmegaAdminApiClient) {
          window.OmegaAdminApiClient.refresh().then(() => { if (current === "admin") show("admin"); }).catch(() => { if (current === "admin") show("admin"); }).finally(() => { if (button.isConnected) { button.disabled = false; button.textContent = "Check authenticated session"; } });
        } else { button.disabled = false; button.textContent = "Client unavailable"; }
      } else if (name === "clear-chat") {
        assistantHistory = [];
        try { sessionStorage.removeItem("omegaplus.assistant.history.v1"); } catch (_) {}
        show("assistant");
      }
    }
    const tool = event.target.closest("[data-research-tool]");
    if (tool) {
      const names = {statfinder:"Stat Finder",simulator:"Match Simulator","hit-rates":"Player Hit Rates",referees:"Referee Analysis","form-edges":"Form Edges",comparison:"Team & Player Comparison"};
      const host = $("ow-research-tool-panel");
      host.innerHTML = panel(names[tool.dataset.researchTool], "Tool input contract", emptyState("Source data required","This tool is not enabled until approved statistical, event and identity sources are configured. OMEGAPLUS will not infer missing observations."));
      host.scrollIntoView({behavior:"smooth",block:"nearest"});
    }
    const dateShift = event.target.closest("[data-date-shift]");
    if (dateShift) {
      const input = $("ow-date"), date = input && input.value ? new Date(input.value + "T12:00:00") : new Date(lagosDateInputValue() + "T12:00:00");
      date.setDate(date.getDate() + Number(dateShift.dataset.dateShift));
      if (input) input.value = selectedMatchdayDate = date.getFullYear()+"-"+String(date.getMonth()+1).padStart(2,"0")+"-"+String(date.getDate()).padStart(2,"0");
    }
    if (event.target.closest("[data-date-today]")) {
      const input = $("ow-date");
      if (input) input.value = selectedMatchdayDate = lagosDateInputValue();
    }
    const status = event.target.closest("[data-match-status]");
    if (status) status.parentElement.querySelectorAll("button").forEach((b) => { const selected = b === status; b.classList.toggle("active", selected); b.setAttribute("aria-pressed", String(selected)); });
    const tab = event.target.closest("[data-local-tab],[data-projection-tab],[data-news-tab],[data-saved-tab],[data-builder-tab]");
    if (tab) {
      tab.parentElement.querySelectorAll("button").forEach((b) => { const selected = b === tab; b.classList.toggle("active", selected); if (b.getAttribute("role") === "tab") { b.setAttribute("aria-selected", String(selected)); b.tabIndex = selected ? 0 : -1; } });
      const key = tab.dataset.localTab || tab.dataset.projectionTab || tab.dataset.newsTab || tab.dataset.savedTab || tab.dataset.builderTab;
      const host = $("ow-tips-panel") || $("ow-projection-panel") || $("ow-builder-panel");
      if (host && tab.dataset.localTab) {
        const recordViews = {
          daily: {title:"Daily OMEGAPLUS picks", description:"Selections published by the OMEGAPLUS engine, with their original publication timestamps and evidence snapshots.", emptyTitle:"No published picks available", emptyBody:"The OMEGAPLUS publication registry is not connected. No external tips or reconstructed selections are displayed.", status:"PICK REGISTRY · NOT CONNECTED"},
          settled: {title:"Settled prediction record", description:"Final scores and win, loss or void settlements linked to the original immutable selection records.", emptyTitle:"No verified settlements available", emptyBody:"The settlement ledger is not connected. A match result alone is not treated as proof of a selection's settlement.", status:"SETTLEMENT LEDGER · NOT CONNECTED"},
          performance: {title:"Prediction performance", description:"Accuracy, market-level performance and return metrics calculated from published selections with verified settlement and price records.", emptyTitle:"Performance cannot yet be calculated", emptyBody:"Verified published selections, settled outcomes and recorded odds are required. No accuracy or ROI figure is estimated from incomplete records.", status:"PERFORMANCE DATA · INSUFFICIENT"}
        };
        const view = recordViews[key] || recordViews.daily;
        host.innerHTML = predictionRecordsPanel(key);
        host.setAttribute("aria-labelledby", tab.id);
      }
      if (host && tab.dataset.projectionTab) { host.innerHTML = panel(tab.textContent, "OMEGAPLUS model research", emptyState("No model output available","The production model endpoint is not connected.")); host.setAttribute("aria-labelledby", tab.id); }
      if (host && tab.dataset.builderTab) host.innerHTML = panel(tab.textContent, "Builder workflow", emptyState("Market and price data required","This builder requires a verified fixture, supported market catalogue, independently sourced prices and correlation-aware calculations. No prices or probabilities are fabricated."), action("Open research-set builder","legacy-builder","primary"));
    }
  }
  function handleChanges(event) {
    if (event.target.matches("#ow-date") && event.target.value) selectedMatchdayDate = event.target.value;
    const pref = event.target.closest("[data-alert-pref]");
    if (pref) {
      alertPrefs[pref.dataset.alertPref] = pref.checked;
      try { sessionStorage.setItem("omegaplus.alert-prefs.v1", JSON.stringify(alertPrefs)); } catch (_) {}
      const status = $("ow-alert-status");
      if (status) status.textContent = "Saved for this browser session. No alert will be delivered until notification services are connected.";
    }
    const status = event.target.closest("[data-match-status]");
    if (status) {
      status.parentElement.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b === status));
    }
  }
  function handlePrompt(event) {
    const button = event.target.closest("[data-prompt]");
    if (!button) return;
    const input = $("ow-assistant-input");
    if (input) { input.value = button.dataset.prompt; input.focus(); }
  }
  function handleSubmit(event) {
    if (event.target.id !== "ow-assistant-form") return;
    event.preventDefault();
    const input = $("ow-assistant-input"), query = input && input.value.trim();
    if (!query) return;
    assistantHistory.push({role:"user",text:query});
    assistantHistory.push({role:"system",text:"The OMEGAPLUS Assistant service is not connected yet. Your query has not been analysed and no answer or prediction has been generated."});
    try { sessionStorage.setItem("omegaplus.assistant.history.v1", JSON.stringify(assistantHistory.slice(-40))); } catch (_) {}
    show("assistant");
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", installNavigation, {once:true});
  else installNavigation();
})();