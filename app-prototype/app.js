const fixtures=[
{id:"fx-101",home:"Northbridge FC",away:"Harbour Athletic",competition:"Premier Division",country:"England",kickoff:"18:30",date:"2026-12-15",status:"scheduled",venue:"Northbridge Ground"},
{id:"fx-102",home:"Kingsport United",away:"Riverside Town",competition:"Premier Division",country:"England",kickoff:"20:00",date:"2026-12-15",status:"scheduled",venue:"Kingsport Arena"},
{id:"fx-103",home:"Eastvale City",away:"Mountain Rovers",competition:"Continental Cup",country:"Spain",kickoff:"19:45",date:"2026-12-15",status:"scheduled",venue:"Eastvale Park"},
{id:"fx-104",home:"Lakeside SC",away:"Metro Stars",competition:"National League",country:"Nigeria",kickoff:"16:00",date:"2026-12-16",status:"scheduled",venue:"Lakeside Stadium"},
{id:"fx-105",home:"Redcliff FC",away:"Westport FC",competition:"Continental Cup",country:"Spain",kickoff:"21:00",date:"2026-12-16",status:"scheduled",venue:"Redcliff Arena"},
{id:"fx-106",home:"Southgate Athletic",away:"Oldcastle",competition:"Premier Division",country:"England",kickoff:"17:30",date:"2026-12-16",status:"live",venue:"Southgate Ground"}
];
// APP-6: explicit provider boundary. Sample data is never promoted to verified/live status.
const DATA_PROVIDER_CONFIG=Object.freeze({
 fixture:{kind:"sample",id:"static-sample-catalogue",status:"available",verified:false,live:false,source:"Local illustrative fixture catalogue",asOf:null},
 forecast:{kind:"unconfigured",id:null,status:"unavailable",verified:false,live:false,source:null,asOf:null}
});
// APP-7 contract implementation is shared with the Node test suite.
const {validateFixtureRecord,validateFixtureCatalogue,assessForecastReadiness}=window.OmegaFixtureContract;
const {validateResearchRequest}=window.OmegaResearchRequestContract;
const {serializeResearchRequest}=window.OmegaResearchSerializer;
const {createResearchRequestLifecycle,createStorageRepository,createMemoryRepository,createAccountScopedRepository}=window.OmegaResearchLifecycle;
const requestRepository=(()=>{const fallback=createMemoryRepository(),fallbackIds=new Set();let primary;try{primary=createStorageRepository(window.sessionStorage,"omegaplus.request-lifecycle.v1");}catch(_){return fallback;}return {save(record){try{primary.save(record);}catch(_){fallbackIds.add(record.request_id);fallback.save(record);}},get(id){if(fallbackIds.has(id))return fallback.get(id);try{return primary.get(id);}catch(_){return fallback.get(id);}},list(){let records;try{records=primary.list();}catch(_){records=[];}const byId=new Map(records.map(record=>[record.request_id,record]));fallback.list().forEach(record=>byId.set(record.request_id,record));return [...byId.values()];}};})();
const requestHistoryScope=(()=>{try{const context=window.OmegaAccountContext;if(!context||typeof context.getAccountScopeId!=="function")return {kind:"session",repository:requestRepository};const id=context.getAccountScopeId();if(typeof id!=="string"||!id.trim())return {kind:"session",repository:requestRepository};return {kind:"account-scoped",repository:createAccountScopedRepository(requestRepository,id)};}catch(_){return {kind:"session",repository:requestRepository};}})();
const requestHistoryScopeNotice=()=>{const tag=document.querySelector("#view-history .tag"),notice=document.querySelector("#view-history .notice");if(tag)tag.textContent=requestHistoryScope.kind==="account-scoped"?"ACCOUNT-SCOPED (LOCAL)":"SESSION ONLY";if(notice){const heading=notice.querySelector("b"),paragraph=notice.querySelector("p");if(heading)heading.textContent=requestHistoryScope.kind==="account-scoped"?"Account-scoped local history":"Local history only";if(paragraph)paragraph.textContent=requestHistoryScope.kind==="account-scoped"?"Records are partitioned using the account scope supplied by the host authentication context, but remain in this browser session. They are not synced to a server. The host must enforce authentication and authorization; this prototype does not establish either.":"Records use browser session storage when available. They are not synced to an account or server and may disappear when the browser session ends. No request can be submitted from this screen.";}};requestHistoryScopeNotice();
const requestLifecycle=createResearchRequestLifecycle({validator:validateResearchRequest,serializer:serializeResearchRequest,repository:requestHistoryScope.repository,idFactory:()=>window.crypto?.randomUUID?window.crypto.randomUUID():"req-"+Date.now()+"-"+Math.random().toString(36).slice(2),clock:()=>new Date().toISOString()});
const DataProviders=Object.freeze({
 fixture:{getStatus:()=>({...DATA_PROVIDER_CONFIG.fixture}),list:()=>fixtures.map(f=>({...f,time_zone:"Africa/Lagos",source_id:DATA_PROVIDER_CONFIG.fixture.id,source_name:DATA_PROVIDER_CONFIG.fixture.source,verified:false,live:false,as_of:null}))},
 forecast:{getStatus:()=>({...DATA_PROVIDER_CONFIG.forecast}),isAvailable:()=>false,request:async()=>({ok:false,status:"unavailable",reason:"forecast_provider_not_configured",message:"No forecast provider is configured. No request was sent."})}
});
function providerLabel(status){return status.kind==="sample"?"Illustrative sample data":status.kind==="live"?"Live provider data":"Provider unavailable";}
function renderFixtureValidation(){
 const records=DataProviders.fixture.list(),results=validateFixtureCatalogue(records);
 const counts=results.reduce((a,r)=>(a[r.status]=(a[r.status]||0)+1,a),{});
 const el=$("fixture-validation-status");if(!el)return;
 const summary=["invalid","stale","freshness_unknown","valid_unverified","valid_verified"].map(k=>k+": "+(counts[k]||0)).join(" · ");
 el.innerHTML=`<b>Fixture contract: ${results.length} record(s) checked</b><span>${summary}</span><span>All current sample records are unverified; source timestamps are absent, so freshness cannot be established.</span>`;
}
function renderProviderStatus(){
 const f=DataProviders.fixture.getStatus(),p=DataProviders.forecast.getStatus();
 const fixture=$("data-provider-status"),forecast=$("prediction-provider-status");
 if(fixture)fixture.innerHTML=`<b>Fixture source: ${providerLabel(f)}</b><span>${f.source} · verification: ${f.verified?"verified":"not verified"} · live feed: ${f.live?"connected":"unavailable"} · timestamp: not supplied</span>`;
 if(forecast)forecast.innerHTML=`<b>Forecast source: ${providerLabel(p)}</b><span>${p.message||"No endpoint, authentication, model service or live response source is connected."}</span>`;
}
const selected=new Set(),$=id=>document.getElementById(id);
function escapeHTML(value){return String(value??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));}
const allowedMarkets=new Set(["match_result","over_2_5","both_teams_to_score","double_chance"]);
function fixtureAssessment(id){return validateFixtureCatalogue(DataProviders.fixture.list()).find(r=>r.fixture.id===id)||null;}
function forecastGate(ids,assignments,providerAvailable){return assessForecastReadiness(DataProviders.fixture.list(),ids,assignments,providerAvailable);}
const names={overview:"Overview",fixtures:"Fixtures",predictions:"Prediction Centre",builder:"Multi-Match Builder",history:"Request History",command:"Command Centre"},storeKey="omegaplus.research-set.v1";
function loadSelection(){try{const saved=JSON.parse(sessionStorage.getItem(storeKey)||"[]");if(!Array.isArray(saved))throw new Error("invalid_selection_state");saved.filter(id=>typeof id==="string"&&fixtures.some(f=>f.id===id)).forEach(id=>selected.add(id));}catch(_){try{sessionStorage.removeItem(storeKey);}catch(__){}}}
function saveSelection(){try{sessionStorage.setItem(storeKey,JSON.stringify([...selected]));}catch(_){}}
function go(view){if(!names[view])return;document.querySelectorAll(".view").forEach(x=>x.classList.toggle("active",x.id==="view-"+view));document.querySelectorAll(".nav-item").forEach(x=>x.classList.toggle("active",x.dataset.view===view));$("page-name").textContent=names[view];$("menu-toggle").setAttribute("aria-expanded","false");document.querySelector(".sidebar").classList.remove("open");if(view==="builder")renderSelected();if(view==="history"){renderRequestHistory();renderForecastResultHistory();renderForecastEvaluationDashboard();}window.scrollTo({top:0,behavior:"smooth"});}
function row(f){const on=selected.has(f.id);return `<article class="fixture-row"><button class="fixture-open" data-detail="${escapeHTML(f.id)}" aria-label="View details for ${escapeHTML(f.home)} versus ${escapeHTML(f.away)}"><div class="fixture-main"><b>${escapeHTML(f.home)} <span style="color:#8294aa">vs</span> ${escapeHTML(f.away)}</b><small>${escapeHTML(f.competition)} · ${escapeHTML(f.country)} · ${escapeHTML(f.date)}</small></div></button><div class="fixture-meta">${escapeHTML(f.kickoff)} WAT<small>Kick-off</small></div><div class="fixture-status">${escapeHTML(f.status)}</div><button class="select-fixture ${on?"selected":""}" data-select="${escapeHTML(f.id)}">${on?"✓ Added":"+ Add to set"}</button></article>`;}
function filteredFixtures(){const q=$("fixture-search").value.trim().toLowerCase(),comp=$("competition-filter").value,country=$("country-filter").value,status=$("status-filter").value,date=$("date-filter").value;return DataProviders.fixture.list().filter(f=>(!q||[f.home,f.away,f.competition,f.country].join(" ").toLowerCase().includes(q))&&(!comp||f.competition===comp)&&(!country||f.country===country)&&(!status||f.status===status)&&(!date||f.date===date));}
function renderFixtures(){
 const list=filteredFixtures().slice().sort((a,b)=>(a.date+" "+a.kickoff).localeCompare(b.date+" "+b.kickoff));
 if(!list.length){$("all-fixtures").innerHTML='<div class="empty-state">No fixtures match this view. A verified fixture feed is required for real matchday data.</div>';}
 else{
  const groups=new Map();
  list.forEach(f=>{const key=f.date+"|"+f.competition+"|"+f.country;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(f);});
  $("all-fixtures").innerHTML=[...groups.entries()].map(([key,items])=>{
   const [date,competition,country]=key.split("|");
   return '<section class="fixture-group"><header class="fixture-group-heading"><span>'+escapeHTML(date)+'</span><b>'+escapeHTML(competition)+'</b><small>'+escapeHTML(country)+' · '+items.length+' match'+(items.length===1?'':'es')+'</small></header>'+items.map(row).join("")+'</section>';
  }).join("");
 }
 $("result-count").textContent=list.length+" fixture record(s) · provider verification shown per record";
 const detail=$("fixture-detail");if(!detail.hidden&&!list.some(f=>f.id===detail.dataset.fixtureId))detail.hidden=true;
}
// Explicit bridge for full-workspace handoffs; refreshes the legacy fixture view after it becomes visible.
window.OmegaLegacyFixtureView = Object.freeze({ refresh: renderFixtures, showView(view){go(view);}, showFixtures(){go("fixtures");renderFixtures();} });
function renderSelected(){const list=fixtures.filter(f=>selected.has(f.id));$("selected-fixtures").innerHTML=list.length?list.map(row).join(""):'<div class="empty-state">No fixtures selected. Open Fixture Discovery and add fixtures to this research set.</div>';$("builder-total").textContent=list.length;$("builder-subtitle").textContent=list.length?list.length+" fixture(s) in this session.":"No fixtures selected yet.";$("slip-count").textContent=list.length;$("overview-selections").textContent=String(list.length).padStart(2,"0");}
function renderOverview(){$("overview-fixtures").innerHTML=fixtures.slice(0,3).map(row).join("");$("fixture-count").textContent=fixtures.length;}
function showDetail(id){
 const f=fixtures.find(item=>item.id===id);if(!f)return;
 const panel=$("fixture-detail");panel.dataset.fixtureId=id;panel.hidden=false;
 panel.innerHTML=`<div class="detail-heading"><div><span class="eyebrow">MATCH CENTRE · SAMPLE RECORD</span><h2>${escapeHTML(f.home)} vs ${escapeHTML(f.away)}</h2><p>${escapeHTML(f.competition)} · ${escapeHTML(f.country)}</p></div><button class="text-button" data-close-detail>Close ×</button></div>
 <div class="match-centre-tabs" role="tablist" aria-label="Match analysis sections">
  <button type="button" id="match-tab-overview" class="match-tab active" role="tab" aria-selected="true" aria-controls="match-centre-panel" tabindex="0" data-match-tab="overview">Overview</button>
  <button type="button" id="match-tab-statistics" class="match-tab" role="tab" aria-selected="false" aria-controls="match-centre-panel" tabindex="-1" data-match-tab="statistics">Statistics</button>
  <button type="button" id="match-tab-projections" class="match-tab" role="tab" aria-selected="false" aria-controls="match-centre-panel" tabindex="-1" data-match-tab="projections">Projections</button>
  <button type="button" id="match-tab-lineups" class="match-tab" role="tab" aria-selected="false" aria-controls="match-centre-panel" tabindex="-1" data-match-tab="lineups">Lineups</button>
 </div>
 <div class="match-centre-panel" id="match-centre-panel" role="tabpanel" aria-labelledby="match-tab-overview" tabindex="0">
  <div class="detail-grid"><div><small>Date</small><b>${escapeHTML(f.date)}</b></div><div><small>Kick-off</small><b>${escapeHTML(f.kickoff)} WAT</b></div><div><small>Status</small><b>${escapeHTML(f.status)}</b></div><div><small>Venue (illustrative)</small><b>${escapeHTML(f.venue)}</b></div></div>
  <p class="detail-warning">Illustrative sample only. Team, venue, competition, date and status are not verified fixture information.</p>
  <button class="button button-primary" data-select="${escapeHTML(f.id)}">${selected.has(f.id)?"Remove from research set":"Add to research set"}</button>
 </div>`;
}
function toggle(id){if(!fixtures.some(f=>f.id===id))return;if(selected.has(id))selected.delete(id);else selected.add(id);saveSelection();renderFixtures();renderSelected();renderOverview();if($("fixture-detail").dataset.fixtureId===id)showDetail(id);}

function commandFeedback(message,kind="info"){const el=$("command-feedback");el.textContent=message;el.dataset.kind=kind;}
function resolveFixture(query){
 const q=query.trim().toLowerCase();
 if(!q)return {kind:"none"};
 const hits=fixtures.filter(f=>[f.home,f.away,f.competition,f.country].some(v=>v.toLowerCase().includes(q)));
 return hits.length===1?{kind:"one",fixture:hits[0]}:hits.length?{kind:"many",fixtures:hits}:{kind:"none"};
}
function resolveMarket(query){
 const q=query.trim().toLowerCase();
 const aliases=[["over_2_5",["over 2.5","over 2.5 goals","over2.5"]],["both_teams_to_score",["btts","both teams to score"]],["match_result",["match result","1x2","winner"]],["double_chance",["double chance"]]];
 return aliases.find(([,terms])=>terms.some(t=>q===t||q.includes(t)))?.[0]||null;
}
function runCommand(raw){
 const value=raw.trim(),v=value.toLowerCase();
 if(!v){commandFeedback("Enter a command first.","warning");return;}
 const nav=[["fixtures",["show fixtures","open fixtures","find fixtures"]],["predictions",["open prediction centre","open predictions","prediction centre"]],["builder",["open builder","open research builder","show research set"]],["overview",["show overview","open overview","dashboard"]]];
 const route=nav.find(([,terms])=>terms.includes(v));
 if(route){go(route[0]);commandFeedback("Opened "+names[route[0]]+".","success");return;}
 if(v==="open request history"||v==="show request history"||v==="request history"){go("history");commandFeedback("Opened local request history. Records are stored only in this browser tab session.","success");return;}
 if(v==="validate research set"||v==="validate set"){go("builder");validateResearchSet();commandFeedback($("builder-validation").textContent,"warning");return;}
 if(v==="clear research set"||v==="clear selections"){
  selected.clear();manualOrder=[];marketAssignments={};persistBuilderState();renderSelected();renderFixtures();renderOverview();go("builder");commandFeedback("Research set cleared for this browser session. No external data was changed.","success");return;
 }
 if(v.startsWith("open market ")||v.startsWith("select market ")){
  const market=resolveMarket(value.replace(/^(open|select) market\s+/i,""));
  if(!market){commandFeedback("Market not recognised. Supported markets: match result, Over 2.5 goals, BTTS, double chance.","warning");return;}
  go("predictions");$("forecast-market").value=market;
  commandFeedback("Selected "+$("forecast-market").selectedOptions[0].text+" in Prediction Centre. This only configures the local request preview; no forecast was requested.","success");return;
 }
 if(v.startsWith("find ")||v.startsWith("search fixtures for ")){
  const q=value.replace(/^find\s+/i,"").replace(/^search fixtures for\s+/i,"");
  const found=resolveFixture(q);
  if(found.kind==="one"){go("fixtures");$("fixture-search").value=q;renderFixtures();showDetail(found.fixture.id);commandFeedback("Found one matching sample fixture: "+found.fixture.home+" vs "+found.fixture.away+". Record is illustrative and unverified.","success");return;}
  if(found.kind==="many"){go("fixtures");$("fixture-search").value=q;renderFixtures();commandFeedback("More than one fixture matched. Refine the search: "+found.fixtures.map(f=>f.home+" vs "+f.away).join("; "),"warning");return;}
  commandFeedback("No sample fixture matched “"+q+"”. Try a team, competition or country name.","warning");return;
 }
 if(v.startsWith("add ")&&v.endsWith(" to research set")){
  const q=value.slice(4,-" to research set".length).trim(),found=resolveFixture(q);
  if(found.kind==="one"){if(selected.has(found.fixture.id)){commandFeedback("That fixture is already in the research set.","warning");return;}toggle(found.fixture.id);go("builder");commandFeedback("Added "+found.fixture.home+" vs "+found.fixture.away+" to the local research set. Assign a market in the builder.","success");return;}
  if(found.kind==="many"){commandFeedback("Ambiguous fixture name. Specify a unique team or fixture: "+found.fixtures.map(f=>f.home+" vs "+f.away).join("; "),"warning");return;}
  commandFeedback("No matching sample fixture found; nothing was added.","warning");return;
 }
 if(v.startsWith("remove ")&&v.endsWith(" from research set")){
  const q=value.slice(7,-" from research set".length).trim(),found=resolveFixture(q);
  if(found.kind==="one"&&selected.has(found.fixture.id)){toggle(found.fixture.id);commandFeedback("Removed "+found.fixture.home+" vs "+found.fixture.away+" from the local research set.","success");return;}
  commandFeedback(found.kind==="many"?"More than one fixture matched. Refine the command.":"No selected matching fixture found; nothing was removed.","warning");return;
 }
 if(v.startsWith("assign ")&&v.includes(" market to ")){
  const match=value.match(/^assign\s+(.+?)\s+market to\s+(.+)$/i),market=match&&resolveMarket(match[1]),found=match&&resolveFixture(match[2]);
  if(!match||!market){commandFeedback("Could not identify that market. Use: assign Over 2.5 market to Northbridge.","warning");return;}
  if(!found||found.kind!=="one"){commandFeedback(found?.kind==="many"?"Fixture name is ambiguous; refine it.":"No matching fixture found.","warning");return;}
  if(!selected.has(found.fixture.id)){commandFeedback("That fixture is not in the research set. Add it first.","warning");return;}
  marketAssignments[found.fixture.id]=market;persistBuilderState();go("builder");renderSelected();commandFeedback("Assigned "+$("forecast-market").querySelector('option[value="'+market+'"]')?.textContent+" to "+found.fixture.home+" vs "+found.fixture.away+". Research only.","success");return;
 }
 commandFeedback("Command not recognised or not supported. Try “find [team]”, “add [team] to research set”, “open market Over 2.5”, “assign BTTS market to [team]”, or “validate research set”.","warning");
}

document.addEventListener("click",e=>{const nav=e.target.closest("[data-view]");if(nav){go(nav.dataset.view);return;}const target=e.target.closest("[data-go]");if(target){go(target.dataset.go);return;}const pick=e.target.closest("[data-select]");if(pick){toggle(pick.dataset.select);return;}const detail=e.target.closest("[data-detail]");if(detail){showDetail(detail.dataset.detail);return;}if(e.target.closest("[data-close-detail]")){$("fixture-detail").hidden=true;return;}const cmd=e.target.closest("[data-command]");if(cmd){runCommand(cmd.dataset.command);return;}});
["fixture-search","competition-filter","country-filter","status-filter","date-filter"].forEach(id=>$(id).addEventListener(id==="fixture-search"?"input":"change",renderFixtures));
$("select-visible").addEventListener("click",()=>{filteredFixtures().forEach(f=>selected.add(f.id));saveSelection();renderFixtures();renderSelected();renderOverview();});
$("clear-visible").addEventListener("click",()=>{filteredFixtures().forEach(f=>selected.delete(f.id));saveSelection();renderFixtures();renderSelected();renderOverview();});

$("run-command").addEventListener("click",()=>runCommand($("command-input").value));
$("command-input").addEventListener("keydown",e=>{if(e.key==="Enter")runCommand(e.target.value);});
$("menu-toggle").addEventListener("click",()=>{document.querySelector(".sidebar").classList.toggle("open");$("menu-toggle").setAttribute("aria-expanded",String(document.querySelector(".sidebar").classList.contains("open")));});
loadSelection();renderProviderStatus();renderFixtureValidation();renderOverview();renderFixtures();


// APP-3 Prediction Centre: request configuration and honest offline state.
function initPredictionCentre(){
 const fixture=$("forecast-fixture"),status=$("forecast-request-status");
 if(!fixture||!status)return;
 fixture.innerHTML=DataProviders.fixture.list().map(f=>`<option value="${f.id}">${f.home} vs ${f.away} — ${f.date} (${f.country}) · SAMPLE</option>`).join("");
 $("check-forecast-readiness").addEventListener("click",()=>{
  const f=fixtures.find(item=>item.id===fixture.value),market=$("forecast-market").value;
  status.className="request-status blocked";
  const unavailable=DataProviders.forecast.getStatus(),gate=forecastGate(f?[f.id]:[],f?{[f.id]:market}:{},DataProviders.forecast.isAvailable()),assessment=f?fixtureAssessment(f.id):null;
  status.innerHTML=`<b>Blocked — ${gate.blockers.length} readiness blocker(s)</b><span>Selected fixture: ${f?f.home+" vs "+f.away:"Not selected"}</span><span>Fixture contract: ${assessment?assessment.status:"not found"}${assessment&&assessment.issues.length?" · "+assessment.issues.join(", "):""}</span><span>Market key: ${market}</span><span>Blockers: ${gate.blockers.join(" · ")}</span><span>Forecast provider: ${unavailable.status}. No request was sent; no forecast values exist.</span>`;
 });
 $("reset-forecast").addEventListener("click",()=>{
  fixture.selectedIndex=0;$("forecast-market").selectedIndex=0;
  status.className="request-status";status.textContent="No request has been submitted.";
 });
}
initPredictionCentre();

// APP-28: status tracking is intentionally unconfigured until an approved adapter is supplied.
function renderResearchJobStatusPanel(state){
 const target=$("research-job-status-panel");if(!target)return;
 const labels={
  unconfigured:["Status retrieval unavailable","No approved provider adapter is configured. No status request has been sent."],
  idle:["Ready for provider connection","A validated request/job identity and approved provider adapter are required."],
  loading:["Retrieving job status","Waiting for the approved provider response. No forecast is shown before completion."],
  ready:["Job status retrieved","The response passed identity, schema and lifecycle-transition validation."],
  blocked:["Status retrieval blocked","The request/job identity is invalid or the provider adapter is unavailable."],
  error:["Status retrieval rejected","The provider response could not be safely accepted. No unvalidated status is displayed."],
  cancelled:["Status retrieval cancelled","The in-flight observation was invalidated and will not update this view."]
 };
 const copy=labels[state.phase]||labels.error;
 target.className="provider-status provider-offline";
 target.innerHTML="<b>"+escapeHTML(copy[0])+"</b><span>"+escapeHTML(copy[1])+"</span>";
 if(state.data)target.innerHTML+="<span>Request "+escapeHTML(state.data.request_id)+" · Job "+escapeHTML(state.data.job_id)+" · "+escapeHTML(state.data.status)+"</span>";
}
const researchJobStatusController=window.OmegaResearchJobStatusController
 ?window.OmegaResearchJobStatusController.createResearchJobStatusController({client:null,onChange:renderResearchJobStatusPanel})
 :null;
if(researchJobStatusController){
 renderResearchJobStatusPanel(researchJobStatusController.getState());
 window.OmegaPlusResearchJobStatus=researchJobStatusController;
}

// APP-20: render only validated job/result envelopes; this bridge performs no submission or I/O.
function renderForecastJobResponse(response){
 const target=$("forecast-result-content");
 if(!target)return {rendered:false,reason:"result_mount_missing"};
 const renderer=window.OmegaForecastResultView;
 const jobs=window.ResearchJobResponse;
 const results=window.ForecastResultContract;
 if(!renderer||!jobs||!results)return {rendered:false,reason:"renderer_contract_unavailable"};
 target.innerHTML=renderer.renderJobState(response,{validateJob:jobs.validateResponse,validateResult:results.validateForecastResult});
 return {rendered:true,status:response&&response.status||"empty"};
}
window.OmegaPlusForecastPresentation=Object.freeze({render:renderForecastJobResponse});
renderForecastJobResponse(null);


// APP-4 Multi-Match Builder research workspace.
const marketOptions=[
 ["match_result","Match result"],["over_2_5","Over 2.5 goals"],["both_teams_to_score","Both teams to score"],["double_chance","Double chance"]
];
let marketAssignments={};
let manualOrder=[];
function persistBuilderState(){
 saveSelection();
 try{sessionStorage.setItem("omegaplus.market-assignments.v1",JSON.stringify(marketAssignments));sessionStorage.setItem("omegaplus.fixture-order.v1",JSON.stringify(manualOrder));}catch(_){}
}
function restoreBuilderState(){
 try{
  const savedMarkets=JSON.parse(sessionStorage.getItem("omegaplus.market-assignments.v1")||"{}");
  const savedOrder=JSON.parse(sessionStorage.getItem("omegaplus.fixture-order.v1")||"[]");
  if(!savedMarkets||typeof savedMarkets!=="object"||Array.isArray(savedMarkets)||!Array.isArray(savedOrder))throw new Error("invalid_builder_state");
  if(Object.entries(savedMarkets).some(([id,market])=>typeof id!=="string"||!fixtures.some(f=>f.id===id)||!allowedMarkets.has(market)))throw new Error("invalid_market_assignment");
  if(savedOrder.some(id=>typeof id!=="string"||!fixtures.some(f=>f.id===id)))throw new Error("invalid_fixture_order");
  marketAssignments=Object.fromEntries(Object.entries(savedMarkets).filter(([id])=>selected.has(id)));
  manualOrder=savedOrder.filter(id=>selected.has(id));
 }catch(_){
  // Treat persisted builder state as one atomic record. Corruption must not
  // leave a partial or stale selection visible in the builder.
  selected.clear();marketAssignments={};manualOrder=[];
  try{sessionStorage.removeItem(storeKey);sessionStorage.removeItem("omegaplus.market-assignments.v1");sessionStorage.removeItem("omegaplus.fixture-order.v1");}catch(__){}
 }
 manualOrder=manualOrder.filter(id=>selected.has(id));
 [...selected].forEach(id=>{if(!manualOrder.includes(id))manualOrder.push(id);});
}
function orderedSelection(){
 const mode=$("builder-sort")?.value||"manual",list=manualOrder.map(id=>fixtures.find(f=>f.id===id)).filter(Boolean);
 if(mode==="date")return list.sort((a,b)=>(a.date+" "+a.kickoff).localeCompare(b.date+" "+b.kickoff));
 if(mode==="country")return list.sort((a,b)=>(a.country+a.date+a.kickoff).localeCompare(b.country+b.date+b.kickoff));
 if(mode==="competition")return list.sort((a,b)=>(a.competition+a.date+a.kickoff).localeCompare(b.competition+b.date+b.kickoff));
 return list;
}
function renderSelected(){
 const list=orderedSelection();
 $("selected-fixtures").innerHTML=list.length?list.map((f,index)=>{
  const assigned=allowedMarkets.has(marketAssignments[f.id])?marketAssignments[f.id]:"",assessment=fixtureAssessment(f.id);
  const options=marketOptions.map(([key,label])=>`<option value="${key}" ${assigned===key?"selected":""}>${label}</option>`).join("");
  return `<article class="builder-fixture-card"><div class="builder-fixture-top"><div><b>${escapeHTML(f.home)} vs ${escapeHTML(f.away)}</b><small>${escapeHTML(f.competition)} · ${escapeHTML(f.country)} · ${escapeHTML(f.date)} · ${escapeHTML(f.kickoff)} WAT</small></div><span class="sample-chip">SAMPLE · ${escapeHTML(assessment.status.replaceAll("_"," "))}</span></div><small class="fixture-contract-issues">${assessment.issues.length?escapeHTML(assessment.issues.join(" · ")) :"Contract checks passed; provider verification still required."}</small><div class="builder-fixture-controls"><label>Market<select class="wide-select fixture-market" data-market-fixture="${escapeHTML(f.id)}"><option value="">Choose a market</option>${options}</select></label><div class="order-controls"><button class="icon-control" data-move-up="${escapeHTML(f.id)}" ${index===0?"disabled":""} aria-label="Move fixture up">↑</button><button class="icon-control" data-move-down="${escapeHTML(f.id)}" ${index===list.length-1?"disabled":""} aria-label="Move fixture down">↓</button><button class="text-button remove-fixture" data-remove-fixture="${escapeHTML(f.id)}">Remove</button></div></div></article>`;
 }).join(""):'<div class="empty-state">No fixtures selected. Add fixtures from Fixture Discovery.</div>';
 $("builder-total").textContent=list.length;$("builder-subtitle").textContent=list.length?list.length+" fixture(s) in this research set.":"No fixtures selected yet.";
 $("slip-count").textContent=list.length;$("overview-selections").textContent=String(list.length).padStart(2,"0");
 $("unique-fixture-count").textContent=new Set(list.map(f=>f.id)).size;
 $("market-assignment-count").textContent=list.filter(f=>marketAssignments[f.id]).length;
 $("unverified-fixture-count").textContent=list.filter(f=>fixtureAssessment(f.id)?.status!=="valid_verified").length;
}
function toggle(id){
 if(!fixtures.some(f=>f.id===id))return;
 if(selected.has(id)){selected.delete(id);manualOrder=manualOrder.filter(x=>x!==id);delete marketAssignments[id];}
 else{selected.add(id);manualOrder.push(id);}
 persistBuilderState();renderFixtures();renderSelected();renderOverview();
 if($("fixture-detail").dataset.fixtureId===id)showDetail(id);
}
function validateResearchSet(){
 const list=orderedSelection(),missing=list.filter(f=>!marketAssignments[f.id]),duplicates=list.length-new Set(list.map(f=>f.id)).size,gate=forecastGate(list.map(f=>f.id),marketAssignments,DataProviders.forecast.isAvailable());
 const box=$("builder-validation");
 if(!list.length){box.className="request-status blocked";box.textContent="Cannot validate an empty research set. Add at least one fixture.";return;}
 if(missing.length||duplicates){box.className="request-status blocked";box.textContent=`Validation incomplete: ${missing.length} fixture(s) have no market; ${duplicates} duplicate fixture(s) detected.`;return;}
 box.className="request-status blocked";box.textContent="Research structure valid, but forecast readiness FAILED. "+gate.blockers.join(" · ")+". Research export remains available and explicitly non-submittable.";
}
function moveFixture(id,direction){
 const index=manualOrder.indexOf(id),next=index+direction;
 if(index<0||next<0||next>=manualOrder.length)return;
 [manualOrder[index],manualOrder[next]]=[manualOrder[next],manualOrder[index]];
 persistBuilderState();$("builder-sort").value="manual";renderSelected();
}

function downloadPreparedRequest(record){
 if(!record||record.status!=="prepared"||!record.prepared||record.prepared.submitted!==false)return false;
 const blob=new Blob([record.prepared.body],{type:record.prepared.content_type}),url=URL.createObjectURL(blob),link=document.createElement("a");
 link.href=url;link.download="omegaplus-research-set-"+record.request_id+".json";document.body.appendChild(link);link.click();link.remove();URL.revokeObjectURL(url);return true;
}
// APP-22: read-only archive. No result insertion or forecast submission occurs here.
let forecastHistoryRepository=null,forecastHistoryQuery="",forecastHistoryMarket="",forecastHistorySelected="";
function getForecastHistoryRepository(){
 if(forecastHistoryRepository)return forecastHistoryRepository;
 const api=window.OmegaForecastResultRepository,job=window.ResearchJobResponse,result=window.ForecastResultContract;
 if(!api||!job||!result)return null;
 try{const storage=window.sessionStorage;if(!storage)return null;forecastHistoryRepository=api.createForecastResultRepository({adapter:api.createStorageAdapter(storage,"omegaplus.forecast-results.v1"),validateJob:job.validateResponse,validateResult:result.validateForecastResult});return forecastHistoryRepository;}catch(_){return null;}
}
function renderForecastResultHistory(){
 const host=$("forecast-result-history");if(!host)return;
 const renderer=window.OmegaForecastHistoryView,repository=getForecastHistoryRepository();
 if(!renderer){host.textContent="History interface unavailable.";return;}
 const output=renderer.render(repository,{query:forecastHistoryQuery,market:forecastHistoryMarket,selectedId:forecastHistorySelected,resultView:window.OmegaForecastResultView});
 host.innerHTML=output.html;
 const search=$("forecast-history-search"),market=$("forecast-history-market");
 if(search)search.addEventListener("input",()=>{forecastHistoryQuery=search.value;renderForecastResultHistory();const next=$("forecast-history-search");if(next){next.focus();next.setSelectionRange(next.value.length,next.value.length);}});
 if(market)market.addEventListener("change",()=>{forecastHistoryMarket=market.value;forecastHistorySelected="";renderForecastResultHistory();});
}
document.addEventListener("click",e=>{const item=e.target.closest("[data-forecast-history-id]");if(item){forecastHistorySelected=item.dataset.forecastHistoryId;renderForecastResultHistory();}});

/* APP-24: read-only evaluation dashboard; it never inserts or computes new evaluations. */
let forecastEvaluationRepository=null,forecastEvaluationQuery="",forecastEvaluationMarket="",forecastEvaluationModel="";
function getForecastEvaluationRepository(){
 if(forecastEvaluationRepository)return forecastEvaluationRepository;
 const api=window.OmegaForecastEvaluationRepository;if(!api||!window.sessionStorage)return null;
 try{
  const key="omegaplus.forecast-evaluations.v1",adapter={readAll(){const raw=window.sessionStorage.getItem(key);return raw===null?[]:JSON.parse(raw);},writeAll(rows){window.sessionStorage.setItem(key,JSON.stringify(rows));}};
  forecastEvaluationRepository=api.createEvaluationRepository({adapter,validateEvaluation:api.validateEvaluation});return forecastEvaluationRepository;
 }catch(_){return null;}
}
function renderForecastEvaluationDashboard(){
 const host=$("forecast-evaluation-dashboard");if(!host)return;
 const renderer=window.OmegaForecastEvaluationView;if(!renderer){host.textContent="Evaluation dashboard unavailable.";return;}
 const output=renderer.render(getForecastEvaluationRepository(),{query:forecastEvaluationQuery,market:forecastEvaluationMarket,model:forecastEvaluationModel});
 host.innerHTML=output.html;
 const search=$("evaluation-search"),market=$("evaluation-market"),model=$("evaluation-model");
 if(search)search.addEventListener("input",()=>{forecastEvaluationQuery=search.value;renderForecastEvaluationDashboard();const next=$("evaluation-search");if(next){next.focus();next.setSelectionRange(next.value.length,next.value.length);}});
 if(market)market.addEventListener("change",()=>{forecastEvaluationMarket=market.value;renderForecastEvaluationDashboard();});
 if(model)model.addEventListener("change",()=>{forecastEvaluationModel=model.value;renderForecastEvaluationDashboard();});
}
function renderRequestHistory(){
 const all=requestLifecycle.list().sort((a,b)=>b.created_at.localeCompare(a.created_at)),host=$("request-history-list"),count=$("request-history-count"),countLabel=$("request-history-count-label");
 if(!host)return;
 const query=($("request-history-search")?.value||"").trim().toLowerCase(),status=$("request-history-status")?.value||"";
 const list=all.filter(record=>{
  if(status&&record.status!==status)return false;
  if(!query)return true;
  const summary=record.request?.fixtures?.map(f=>f.home_team+" vs "+f.away_team).join(" · ")||"No fixture details";
  const eventText=(record.events||[]).flatMap(event=>[event.type,event.at,JSON.stringify(event.details||{})]).join(" ");
  return [record.request_id,record.correlation_id,record.status,record.created_at,record.updated_at,summary,eventText].some(value=>String(value||"").toLowerCase().includes(query));
 });
 if(count)count.textContent=String(list.length);
 if(countLabel)countLabel.textContent="Showing "+list.length+" of "+all.length+" request(s)";
 host.innerHTML=list.length?list.map(record=>{
  const summary=record.request?.fixtures?.map(f=>f.home_team+" vs "+f.away_team).join(" · ")||"No fixture details";
  const actions=record.status==="prepared"?'<button class="text-button" data-request-download="'+escapeHistoryText(record.request_id)+'">Download again</button>':"";
  const cancel=["draft","validated","prepared","rejected"].includes(record.status)?'<button class="text-button" data-request-cancel="'+escapeHistoryText(record.request_id)+'">Cancel</button>':"";
  return '<article class="history-card"><div class="history-top"><div><b>'+escapeHistoryText(record.request_id)+'</b><small>'+escapeHistoryText(record.created_at)+' · '+escapeHistoryText(record.correlation_id)+'</small></div><span class="history-status status-'+escapeHistoryText(record.status)+'">'+escapeHistoryText(record.status.replaceAll("_"," "))+'</span></div><p>'+escapeHistoryText(summary)+'</p><div class="history-actions"><button class="text-button" data-request-inspect="'+escapeHistoryText(record.request_id)+'">Inspect</button>'+actions+cancel+'</div></article>';
 }).join(""):'<div class="empty-state">'+(all.length?"No request records match the current search and status filters.":"No research requests have been prepared in this browser session.")+'</div>';
}
function escapeHistoryText(value){return escapeHTML(value);}
function inspectResearchRequest(id){
 const record=requestLifecycle.get(id),panel=$("request-history-detail");if(!panel)return;
 if(!record){panel.hidden=false;panel.textContent="Request not found in this session.";return;}
 const fixtures=record.request?.fixtures||[],errors=record.errors||[];
 panel.hidden=false;
 panel.innerHTML='<div class="history-detail-heading"><div><span class="eyebrow">REQUEST DETAILS</span><h2>'+escapeHistoryText(record.request_id)+'</h2></div><span class="history-status status-'+record.status+'">'+record.status+'</span></div>'+
 '<div class="history-detail-grid"><div><small>Correlation ID</small><b>'+escapeHistoryText(record.correlation_id)+'</b></div><div><small>Created</small><b>'+escapeHistoryText(record.created_at)+'</b></div><div><small>Updated</small><b>'+escapeHistoryText(record.updated_at)+'</b></div><div><small>Submission</small><b>Disabled · not submitted</b></div></div>'+
 '<h3>Fixtures ('+fixtures.length+')</h3><ul>'+fixtures.map(f=>'<li>'+escapeHistoryText(f.home_team)+' vs '+escapeHistoryText(f.away_team)+' · '+escapeHistoryText(f.market_key)+'</li>').join("")+'</ul>'+
 (errors.length?'<h3>Validation errors</h3><ul>'+errors.map(e=>'<li>'+escapeHistoryText(e.code)+' · '+escapeHistoryText(e.path)+' · '+escapeHistoryText(e.message)+'</li>').join("")+'</ul>':'')+
 '<section class="request-event-timeline" aria-label="Request lifecycle timeline"><h3>Lifecycle events ('+record.events.length+')</h3>'+(record.events.length?'<ol>'+record.events.map((e,index)=>'<li><span class="timeline-step">'+(index+1)+'</span><div><b>'+escapeHistoryText(e.type.replaceAll("_"," "))+'</b><time datetime="'+escapeHistoryText(e.at)+'">'+escapeHistoryText(e.at)+'</time>'+(e.details&&Object.keys(e.details).length?'<small>'+escapeHistoryText(JSON.stringify(e.details))+'</small>':"")+'</div></li>').join("")+'</ol>':'<p>No lifecycle events are recorded.</p>')+'</section>'+
 (record.status==="prepared"?'<button class="button button-primary" data-request-download="'+record.request_id+'">Recover prepared export</button>':'');
}
document.addEventListener("click",e=>{
 const inspect=e.target.closest("[data-request-inspect]");if(inspect){inspectResearchRequest(inspect.dataset.requestInspect);return;}
 const download=e.target.closest("[data-request-download]");if(download){const record=requestLifecycle.get(download.dataset.requestDownload);if(downloadPreparedRequest(record)){const status=$("request-history-feedback");if(status)status.textContent="Prepared export downloaded again. No request was submitted.";}return;}
 const cancel=e.target.closest("[data-request-cancel]");if(cancel){const result=requestLifecycle.cancel(cancel.dataset.requestCancel);const status=$("request-history-feedback");if(status)status.textContent=result.ok?"Request cancelled locally.":"Unable to cancel: "+(result.error?.code||"invalid_transition");renderRequestHistory();return;}
});

function exportResearchSet(){
 const list=orderedSelection(),missing=list.filter(f=>!marketAssignments[f.id]),gate=forecastGate(list.map(f=>f.id),marketAssignments,DataProviders.forecast.isAvailable());
 if(!list.length||missing.length){$("export-status").textContent=!list.length?"Export blocked: add at least one fixture.":"Export blocked: assign a market to every selected fixture.";return;}
 const payload={schema_version:"omegaplus.research-set.v1",record_type:"research_only_not_betting_slip",created_at:new Date().toISOString(),source:"static_app_prototype_sample_data",submission_enabled:false,fixtures:list.map(f=>{const assessment=fixtureAssessment(f.id);return {fixture_id:f.id,home_team:f.home,away_team:f.away,competition:f.competition,country:f.country,kickoff_date:f.date,kickoff_time:f.kickoff,time_zone:"Africa/Lagos",fixture_status:f.status,market_key:marketAssignments[f.id],data_verified:Boolean(f.verified),contract_status:assessment.status,contract_issues:assessment.issues};}),validation:{unique_fixture_count:new Set(list.map(f=>f.id)).size,market_assignments_complete:true,fixture_contract_blockers:gate.blockers,forecast_ready:gate.ready,fixtures_verified:list.every(f=>fixtureAssessment(f.id)?.status==="valid_verified"),forecast_api_connected:false},forecast_readiness:{ready:false,blockers:gate.blockers}};
 const created=requestLifecycle.create(payload);
 if(!created.ok){$("export-status").textContent="Export blocked: "+(created.error?.code||"request_lifecycle_error");return;}
 const prepared=requestLifecycle.prepare(created.record.request_id);
 if(!prepared.ok||prepared.record.status!=="prepared"){$("export-status").textContent="Export blocked: "+(prepared.errors||[prepared.error||{code:"request_not_prepared"}]).map(e=>e.code).join(" · ");renderRequestHistory();return;}
 downloadPreparedRequest(prepared.record);
 $("export-status").textContent="Prepared JSON export created. Request "+prepared.record.request_id+" · not submitted. History is available in Request History.";
 renderRequestHistory();
}
document.addEventListener("change",e=>{
 if(e.target.matches("[data-market-fixture]")){marketAssignments[e.target.dataset.marketFixture]=e.target.value;persistBuilderState();renderSelected();return;}
 if(e.target.id==="builder-sort")renderSelected();
});
document.addEventListener("click",e=>{
 const up=e.target.closest("[data-move-up]");if(up){moveFixture(up.dataset.moveUp,-1);return;}
 const down=e.target.closest("[data-move-down]");if(down){moveFixture(down.dataset.moveDown,1);return;}
 const remove=e.target.closest("[data-remove-fixture]");if(remove){toggle(remove.dataset.removeFixture);return;}
});
$("validate-research-set").addEventListener("click",validateResearchSet);
$("export-research-set").addEventListener("click",exportResearchSet);
$("clear-selections").addEventListener("click",()=>{selected.clear();manualOrder=[];marketAssignments={};persistBuilderState();renderSelected();renderFixtures();renderOverview();$("builder-validation").textContent="Research set cleared.";});
restoreBuilderState();renderSelected();
$("refresh-request-history")?.addEventListener("click",()=>{renderRequestHistory();renderForecastResultHistory();renderForecastEvaluationDashboard();});
$("request-history-search")?.addEventListener("input",renderRequestHistory);
$("request-history-status")?.addEventListener("change",renderRequestHistory);

// Keep fixture discovery results synchronized with the visible search and filters.
document.addEventListener("input",event=>{if(event.target.id==="fixture-search")renderFixtures();});
document.addEventListener("change",event=>{if(["date-filter","competition-filter","country-filter","status-filter"].includes(event.target.id))renderFixtures();});
