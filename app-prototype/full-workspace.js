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
    {label:"RESEARCH",items:[["teams","Teams","⌂"],["players","Players","♙"],["projections","Projections","⌁"],["builders","Bet Builders","▤"],["research","Research Tools","⌕"]]},
    {label:"ENGAGEMENT",items:[["assistant","OMEGAPLUS Assistant","✧"],["newsroom","Newsroom","▤"],["saved","Saved Workspace","☆"],["notifications","Notifications","♧"],["account","Account & Settings","⚙"]]}
  ];
  const titles = {
    matchday:"Matchday",tips:"Tips & Results",competitions:"Competitions",teams:"Team Directory",
    players:"Player Directory",projections:"Projections",builders:"Bet Builders",research:"Research Tools",
    assistant:"OMEGAPLUS Assistant",newsroom:"Newsroom",saved:"Saved Workspace",
    notifications:"Notifications",account:"Account & Settings"
  };
  let current = "matchday";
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
    return '<div class="ow-filterbar"><label class="ow-search"><span>⌕</span><input type="search" data-workspace-search id="ow-matchday-search" placeholder="' + safe(placeholder) + '" aria-label="' + safe(placeholder) + '"></label>' + (extra || '') + '</div>';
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
  function matchdaySourceRecords() {
    const source=window.OmegaMatchCentreFixtureSource;
    if(!source||typeof source.list!=="function")return {records:[],error:null,provider:null};
    try{const records=source.list();if(!Array.isArray(records))throw new TypeError("Fixture source list() must return an array.");return {records,error:null,provider:source.name||"Configured fixture adapter"};}
    catch(error){return {records:[],error:error.message||"Fixture source failed.",provider:null};}
  }
  function matchdayStatusFilter() {
    const active=document.querySelector("[data-match-status].active"),value=active?active.dataset.matchStatus:"all";
    return value==="upcoming"?"scheduled":value==="finished"?"completed":value;
  }
  function renderMatchdayResults() {
    const host=$("ow-matchday-results"),summaryHost=$("ow-matchday-summary"),sourceHost=$("ow-matchday-source");
    if(!host||!window.OmegaMatchCentreData)return;
    const source=matchdaySourceRecords(),date=$("ow-date")?.value||"",query=$("ow-matchday-search")?.value||"",competitionId=$("ow-matchday-competition")?.value||"",status=matchdayStatusFilter(),now=Date.now();
    const summary=window.OmegaMatchCentreData.summarize(source.records,{now});
    const valid=window.OmegaMatchCentreData.validateCatalogue(source.records,{now}).filter(r=>r.valid&&r.freshness==="fresh");
    const competitions=[...new Map(valid.map(r=>[r.fixture.competition.id,r.fixture.competition.name])).entries()].sort((a,b)=>a[1].localeCompare(b[1]));
    const select=$("ow-matchday-competition");
    if(select){select.innerHTML='<option value="">All competitions</option>'+competitions.map(([id,name])=>'<option value="'+safe(id)+'">'+safe(name)+'</option>').join("");select.value=competitions.some(([id])=>id===competitionId)?competitionId:"";}
    const rows=window.OmegaMatchCentreData.filterFixtures(source.records,{date,status,query,competitionId:select?.value||"",now});
    if(summaryHost)summaryHost.innerHTML=[stat("Source records",summary.total,"From configured adapter"),stat("Fresh records",summary.valid_fresh,"Schema-valid within six hours"),stat("Verified",summary.verified,"Verification flag retained"),stat("Rejected / stale",summary.invalid+summary.stale,summary.invalid+" invalid · "+summary.stale+" stale")].join("");
    if(sourceHost)sourceHost.innerHTML=source.error?'<b>Fixture adapter error</b><span>'+safe(source.error)+'</span>':source.provider?'<b>'+safe(source.provider)+'</b><span>Records are validated before display. Verified and unverified states remain distinct.</span>':'<b>No fixture adapter connected</b><span>Integration contract: window.OmegaMatchCentreFixtureSource.list() returns canonical fixture records with stable IDs and source provenance. No sample fallback is loaded.</span>';
    if(!rows.length){host.innerHTML=emptyState(source.error?"Fixture source unavailable":source.records.length?"No matching fresh fixtures":"No fixture records available",source.error||(source.records.length?"No records meet the selected date, status and search filters. Invalid or stale records are excluded.":"Connect an approved fixture adapter. No teams, fixtures, scores, lineups or statistics are manufactured."),"MATCH CENTRE · "+(source.records.length?summary.valid_fresh+" fresh valid record(s)":"SOURCE NOT CONNECTED"));return;}
    host.innerHTML=rows.map(row=>{const f=row.fixture,kickoff=window.OmegaMatchCentreData.formatKickoffWAT(f.kickoff_utc),score=f.status==="completed"?'<b class="ow-match-score">'+f.home_goals+' – '+f.away_goals+'</b>':"",verification=f.verified?"Verified source":"Unverified source";return '<article class="ow-match-row"><div class="ow-match-time"><b>'+safe(kickoff)+' WAT</b><small>'+safe(f.status)+'</small></div><button type="button" class="ow-match-open" data-match-centre-open="'+safe(f.fixture_id)+'"><small>'+safe(f.competition.name)+' · '+safe(f.competition.country||"")+'</small><b>'+safe(f.home_team.name)+' <span>vs</span> '+safe(f.away_team.name)+'</b><small>'+safe(f.season)+' · '+safe(verification)+'</small></button>'+score+'</article>';}).join("");
  }
  function renderMatchday() {
    return hero("MATCHDAY INTELLIGENCE","Football matchday","Filter canonical fixtures by Nigeria date, competition and status, then inspect their provenance.")+
      '<div id="ow-matchday-source" class="ow-source-banner" role="status" aria-live="polite"></div>'+
      '<div class="ow-datebar"><button type="button" data-date-shift="-1" aria-label="Previous day">‹</button><input type="date" id="ow-date" aria-label="Matchday date"><button type="button" data-date-shift="1" aria-label="Next day">›</button><button type="button" data-date-today>Today</button><div class="ow-status-tabs" role="group" aria-label="Fixture status"><button class="active" data-match-status="all">All</button><button data-match-status="upcoming">Upcoming</button><button data-match-status="live">Live</button><button data-match-status="finished">Finished</button></div></div>'+
      '<div class="ow-stat-grid" id="ow-matchday-summary"></div>'+
      panel("Fixtures by competition","Only fresh, schema-valid records from the canonical fixture adapter are displayed.",filterBar("Search teams or competitions",'<select id="ow-matchday-competition" aria-label="Competition filter"><option value="">All competitions</option></select>')+'<div id="ow-matchday-results" aria-live="polite"></div>')+
      '<div id="ow-match-centre-detail"></div>'+
      '<div class="ow-two-col">'+panel("Match Centre contract","Stable fixture identity, UTC kickoff, competition/season, team IDs, status, verification and source provenance are mandatory.",'<ul class="ow-contract-list"><li>Stable fixture and team identifiers</li><li>UTC kickoff converted to Africa/Lagos</li><li>Duplicate and conflicting identities rejected</li><li>Source retrieval timestamp freshness checked</li><li>Full-time score required for completed matches</li></ul>')+
      panel("Provider status","No fixture source is bundled with this prototype.",emptyState("No feed connected","Production credentials and an approved fixture provider are still required."))+'</div>';
  }
  function showMatchCentreDetail(id) {
    const source=matchdaySourceRecords(),rows=window.OmegaMatchCentreData.validateCatalogue(source.records,{now:Date.now()}),row=rows.find(r=>r.fixture&&r.fixture.fixture_id===id&&r.valid&&r.freshness==="fresh"),host=$("ow-match-centre-detail");
    if(!host||!row)return;
    const f=row.fixture,score=f.status==="completed"?f.home_goals+" – "+f.away_goals:"Not available";
    host.innerHTML=panel("Match Centre · "+f.home_team.name+" vs "+f.away_team.name,f.competition.name+" · "+f.season,
      '<div class="ow-detail-grid"><div><small>Kickoff</small><b>'+safe(window.OmegaMatchCentreData.formatKickoffWAT(f.kickoff_utc))+' WAT</b></div><div><small>Status</small><b>'+safe(f.status)+'</b></div><div><small>Full-time score</small><b>'+safe(score)+'</b></div><div><small>Verification</small><b>'+(f.verified?"Verified":"Unverified")+'</b></div><div><small>Provider</small><b>'+safe(f.source.provider)+'</b></div><div><small>Source record</small><b>'+safe(f.source.record_id)+'</b></div><div><small>Retrieved</small><b>'+safe(f.source.retrieved_at_utc)+'</b></div><div><small>Fingerprint</small><b>'+safe(f.source.fingerprint)+'</b></div></div><p class="ow-inline-status">Form, head-to-head, lineups, event statistics and projections require their own verified services. They are not inferred from fixture metadata.</p>');
    host.scrollIntoView({behavior:"smooth",block:"nearest"});
  }
  function renderTips() {
    return hero("PREDICTION RECORD","Tips & Results","Review published OMEGAPLUS selections, inspect their evidence and track verified settlements.") +
      sourceBanner() +
      '<div class="ow-tabbar" role="tablist"><button class="active" data-local-tab="daily">Daily Picks</button><button data-local-tab="settled">Settled Record</button><button data-local-tab="performance">Performance</button></div>' +
      '<div id="ow-tips-panel">' + panel("Daily OMEGAPLUS picks","Only selections published by the OMEGAPLUS engine will appear here.",emptyState("No published picks available","No connected publication feed is configured. This screen will not substitute external provider tips or fabricated selections.","PICK REGISTRY · NOT CONNECTED")) + '</div>' +
      '<div class="ow-stat-grid">' + stat("Published selections","—","No publication records") + stat("Settled selections","—","No verified settlements") + stat("Accuracy","—","Requires settled denominators") + stat("Return / ROI","—","Requires price and stake ledger") + '</div>';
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
      '<div class="ow-tabbar" role="tablist"><button class="active" data-projection-tab="matches">Match projections</button><button data-projection-tab="players">Player projections</button><button data-projection-tab="edges">Form edges</button><button data-projection-tab="ratings">Ratings & card risk</button></div>' +
      '<div id="ow-projection-panel">' + panel("Match projections","Match outcome and goal-market estimates will be generated only by approved OMEGAPLUS model services.",emptyState("No OMEGAPLUS projections available","The forecast endpoint is not connected. Third-party predictions and model outputs are explicitly excluded from the production prediction path.","OMEGAPLUS MODEL · OFFLINE")) + '</div>' +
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
  const renderers = {matchday:renderMatchday,tips:renderTips,competitions:renderCompetitions,teams:renderTeams,players:renderPlayers,projections:renderProjections,builders:renderBuilders,research:renderResearch,assistant:renderAssistant,newsroom:renderNewsroom,saved:renderSaved,notifications:renderNotifications,account:renderAccount};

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
    document.addEventListener("input", handleMatchdayFilterInput);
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
      if (input && !input.value) input.value = window.OmegaMatchCentreData.formatDateWAT(new Date().toISOString());
      renderMatchdayResults();
    }
  }
  function handleActions(event) {
    const actionEl = event.target.closest("[data-workspace-action]");
    if (actionEl) {
      const name = actionEl.dataset.workspaceAction;
      if (name === "legacy-fixtures" || name === "legacy-builder") {
        const view = name === "legacy-fixtures" ? "fixtures" : "builder";
        document.querySelectorAll(".content > .view").forEach((el) => el.classList.toggle("active", el.id === "view-" + view));
        document.querySelectorAll(".sidebar .nav-item").forEach((el) => el.classList.toggle("active", el.dataset.view === view));
        $("page-name").textContent = view === "fixtures" ? "Fixtures" : "Multi-Match Builder";
        window.scrollTo({top:0,behavior:"auto"});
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
      const kind = tool.dataset.researchTool;
      if (kind === "form-edges") {
        host.innerHTML = panel(names[kind], "Compare an OMEGAPLUS-owned forecast with a complete, verified bookmaker price set", '<form id="ow-form-edges-form" class="ow-form"><label>OMEGAPLUS forecast (JSON object)<textarea name="forecast" rows="7" required placeholder=\'{"producer":"OMEGAPLUS","forecast_id":"...","fixture_id":"...","market_key":"match_winner","selection":"home","probability":0.55,"model_id":"...","model_version":"...","input_snapshot_id":"...","generated_at":"2026-11-01T10:00:00Z"}\'></textarea></label><label>Verified bookmaker prices (JSON array)<textarea name="prices" rows="8" required placeholder=\'[{"fixture_id":"...","market_key":"match_winner","selection":"home","bookmaker":"...","decimal_odds":1.8,"source_id":"...","captured_at":"2026-11-01T09:55:00Z","verified":true},{"fixture_id":"...","market_key":"match_winner","selection":"draw","bookmaker":"...","decimal_odds":3.5,"source_id":"...","captured_at":"2026-11-01T09:55:00Z","verified":true},{"fixture_id":"...","market_key":"match_winner","selection":"away","bookmaker":"...","decimal_odds":4.5,"source_id":"...","captured_at":"2026-11-01T09:55:00Z","verified":true}]\'></textarea></label><label>Complete outcome list (comma-separated)<input name="selections" required placeholder="home, draw, away"></label><label>Analysis cutoff (optional, ISO date-time)<input name="cutoff" placeholder="2026-11-01T10:00:00Z"></label><label>Maximum price age in minutes<input name="max_age" type="number" min="1" value="60" required></label><button class="ow-button primary" type="submit">Compare forecast and market</button></form><div id="ow-form-edges-output" aria-live="polite"></div>');
      } else if (["statfinder","hit-rates","comparison","referees","simulator"].includes(kind)) {
        const fields = kind === "statfinder"
          ? '<label>Team name<input name="team" required placeholder="Exact team name in records"></label>'
          : kind === "comparison"
            ? '<label>Team A<input name="team_a" required></label><label>Team B<input name="team_b" required></label>'
            : kind === "referees"
              ? '<label>Referee ID<input name="referee_id" required></label>'
              : kind === "simulator"
                ? '<label>Home team<input name="home_team" required></label><label>Away team<input name="away_team" required></label><label>Minimum verified home/away sample<input name="min_sample" type="number" min="1" value="3" required></label>'
                : '<label>Player ID<input name="player_id" required></label><label>Metric key<input name="metric" required placeholder="e.g. shots_on_target"></label><label>Hit threshold<input name="threshold" type="number" min="0" step="any" required></label>';
        host.innerHTML = panel(names[kind], kind === "simulator" ? "Exploratory baseline from verified completed home/away results; not a production forecast" : "Calculate from supplied verified observations", '<form id="ow-analytics-form" class="ow-form" data-analytics-kind="' + kind + '"><label>Source-backed records (JSON array)<textarea name="records" rows="8" required placeholder="' + (kind === "hit-rates" ? '[{"fixture_id":"...","player_id":"...","metric":"shots_on_target","value":2,"observed_at":"2026-11-01T12:00:00Z","source_id":"...","verified":true}]' : kind === "referees" ? '[{"fixture_id":"...","referee_id":"...","event_type":"yellow_card","minute":35,"observed_at":"2026-11-01T12:00:00Z","source_id":"...","verified":true}]' : '[{"fixture_id":"...","kickoff_utc":"2026-11-01T12:00:00Z","retrieved_at":"2026-11-01T15:00:00Z","competition":"...","home_team":"...","away_team":"...","home_goals":2,"away_goals":1,"status":"completed","verified":true,"source_id":"..."}]') + '"></textarea></label>' + fields + '<label>Analysis cutoff (optional, ISO date-time)<input name="cutoff" placeholder="2026-11-02T00:00:00Z"></label><button class="ow-button primary" type="submit">Calculate statistics</button></form><div id="ow-analytics-output" aria-live="polite"></div>');
      } else {
        host.innerHTML = panel(names[kind], "Tool input contract", emptyState("Source data required","This tool remains unavailable until its event-specific source contract and calculations are implemented. No observations or model outputs are inferred."));
      }
      host.scrollIntoView({behavior:"smooth",block:"nearest"});
    }
    const matchDetail=event.target.closest("[data-match-centre-open]");
    if(matchDetail)showMatchCentreDetail(matchDetail.dataset.matchCentreOpen);
    const dateShift=event.target.closest("[data-date-shift]");
    if(dateShift){const input=$("ow-date"),date=input&&input.value?new Date(input.value+"T12:00:00"):new Date();date.setDate(date.getDate()+Number(dateShift.dataset.dateShift));if(input)input.value=date.getFullYear()+"-"+String(date.getMonth()+1).padStart(2,"0")+"-"+String(date.getDate()).padStart(2,"0");renderMatchdayResults();}
    if(event.target.closest("[data-date-today]")){const input=$("ow-date");if(input)input.value=window.OmegaMatchCentreData.formatDateWAT(new Date().toISOString());renderMatchdayResults();}
    const status=event.target.closest("[data-match-status]");
    if(status){status.parentElement.querySelectorAll("button").forEach(b=>b.classList.toggle("active",b===status));renderMatchdayResults();}
    const tab = event.target.closest("[data-local-tab],[data-projection-tab],[data-news-tab],[data-saved-tab],[data-builder-tab]");
    if (tab) {
      tab.parentElement.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b === tab));
      const key = tab.dataset.localTab || tab.dataset.projectionTab || tab.dataset.newsTab || tab.dataset.savedTab || tab.dataset.builderTab;
      const host = $("ow-tips-panel") || $("ow-projection-panel") || $("ow-builder-panel");
      if (host && tab.dataset.localTab) host.innerHTML = panel(key === "settled" ? "Settled prediction record" : key === "performance" ? "Performance analysis" : "Daily OMEGAPLUS picks", "Read-only records from the OMEGAPLUS publication ledger.", emptyState("No verified records","The publication and settlement ledger is not connected. No external tips are displayed."));
      if (host && tab.dataset.projectionTab) host.innerHTML = panel(tab.textContent, "OMEGAPLUS model research", emptyState("No model output available","The production model endpoint is not connected."));
      if (host && tab.dataset.builderTab) host.innerHTML = panel(tab.textContent, "Builder workflow", emptyState("Market and price data required","This builder requires a verified fixture, supported market catalogue, independently sourced prices and correlation-aware calculations. No prices or probabilities are fabricated."), action("Open research-set builder","legacy-builder","primary"));
    }
  }
  function handleMatchdayFilterInput(event) { if(event.target.matches("#ow-matchday-search"))renderMatchdayResults(); }
  function handleChanges(event) {
    if(event.target.matches("#ow-date,#ow-matchday-competition"))renderMatchdayResults();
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
    if (event.target.id === "ow-form-edges-form") {
      event.preventDefault();
      const data = new FormData(event.target), output = $("ow-form-edges-output");
      try {
        const forecast = JSON.parse(data.get("forecast"));
        const prices = JSON.parse(data.get("prices"));
        if (!Array.isArray(prices)) throw new Error("Bookmaker prices must be a JSON array.");
        const expectedSelections = String(data.get("selections")).split(",").map(x => x.trim()).filter(Boolean);
        const cutoff = String(data.get("cutoff") || "").trim() || undefined;
        const result = window.OmegaResearchAnalytics.compareFormEdge(forecast, prices, {expectedSelections,cutoff,maxPriceAgeMinutes:Number(data.get("max_age"))});
        output.innerHTML = '<section class="ow-panel"><h2>Form Edge result</h2><p class="ow-inline-status">This is a research comparison, not betting advice. An unavailable result means the forecast or price evidence did not meet the required contract.</p><pre class="ow-analytics-result"></pre></section>';
        output.querySelector("pre").textContent = JSON.stringify(result, null, 2);
      } catch (error) {
        output.innerHTML = '<div class="ow-note" role="alert"><b>Comparison not completed</b><span>' + safe(error.message || "Invalid input.") + '</span></div>';
      }
      return;
    }
    if (event.target.id === "ow-analytics-form") {
      event.preventDefault();
      const form = event.target, data = new FormData(form), kind = form.dataset.analyticsKind;
      const output = $("ow-analytics-output");
      try {
        const records = JSON.parse(data.get("records"));
        if (!Array.isArray(records)) throw new Error("Records must be a JSON array.");
        const cutoff = String(data.get("cutoff") || "").trim() || undefined;
        let result;
        if (kind === "simulator") result = window.OmegaResearchAnalytics.simulateMatch(records, String(data.get("home_team")).trim(), String(data.get("away_team")).trim(), {cutoff,minSample:Number(data.get("min_sample"))});
        else if (kind === "statfinder") result = window.OmegaResearchAnalytics.summarizeTeam(records, String(data.get("team")).trim(), {cutoff});
        else if (kind === "comparison") result = window.OmegaResearchAnalytics.compareTeams(records, String(data.get("team_a")).trim(), String(data.get("team_b")).trim(), {cutoff});
        else if (kind === "referees") result = window.OmegaResearchAnalytics.summarizeRefereeEvents(records, {referee_id:String(data.get("referee_id")).trim(),cutoff});
        else result = window.OmegaResearchAnalytics.summarizePlayerHitRate(records, {player_id:String(data.get("player_id")).trim(),metric:String(data.get("metric")).trim(),threshold:Number(data.get("threshold")),cutoff});
        output.innerHTML = '<section class="ow-panel"><h2>Calculated result</h2><p class="ow-inline-status">Source records are user-supplied; only verified completed matches or verified observations were included. Inspect rejected_count and sample_size before interpretation. Simulator output, if available, is an uncalibrated exploratory Poisson baseline—not a published OMEGAPLUS forecast.</p><pre class="ow-analytics-result"></pre></section>';
        output.querySelector("pre").textContent = JSON.stringify(result, null, 2);
      } catch (error) {
        output.innerHTML = '<div class="ow-note" role="alert"><b>Calculation not completed</b><span>' + safe(error.message || "Invalid input.") + '</span></div>';
      }
      return;
    }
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