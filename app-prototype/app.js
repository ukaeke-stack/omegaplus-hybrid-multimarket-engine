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
const {createResearchRequestLifecycle,createStorageRepository,createMemoryRepository}=window.OmegaResearchLifecycle;
const requestRepository=(()=>{const fallback=createMemoryRepository(),fallbackIds=new Set();let primary;try{primary=createStorageRepository(window.sessionStorage,"omegaplus.request-lifecycle.v1");}catch(_){return fallback;}return {save(record){try{primary.save(record);}catch(_){fallbackIds.add(record.request_id);fallback.save(record);}},get(id){if(fallbackIds.has(id))return fallback.get(id);try{return primary.get(id);}catch(_){return fallback.get(id);}},list(){let records;try{records=primary.list();}catch(_){records=[];}const byId=new Map(records.map(record=>[record.request_id,record]));fallback.list().forEach(record=>byId.set(record.request_id,record));return [...byId.values()];}};})();
const requestLifecycle=createResearchRequestLifecycle({validator:validateResearchRequest,serializer:serializeResearchRequest,repository:requestRepository,idFactory:()=>window.crypto?.randomUUID?window.crypto.randomUUID():"req-"+Date.now()+"-"+Math.random().toString(36).slice(2),clock:()=>new Date().toISOString()});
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
const names={overview:"Overview",fixtures:"Fixtures",predictions:"Prediction Centre",builder:"Multi-Match Builder",history:"Request History","forecast-history":"Forecast History",command:"Command Centre"},storeKey="omegaplus.research-set.v1";
function loadSelection(){try{const saved=JSON.parse(sessionStorage.getItem(storeKey)||"[]");if(!Array.isArray(saved))throw new Error("invalid_selection_state");saved.filter(id=>typeof id==="string"&&fixtures.some(f=>f.id===id)).forEach(id=>selected.add(id));}catch(_){try{sessionStorage.removeItem(storeKey);}catch(__){}}}
function saveSelection(){try{sessionStorage.setItem(storeKey,JSON.stringify([...selected]));}catch(_){}}
function go(view){if(!names[view])return;document.querySelectorAll(".view").forEach(x=>x.classList.toggle("active",x.id==="view-"+view));document.querySelectorAll(".nav-item").forEach(x=>x.classList.toggle("active",x.dataset.view===view));$("page-name").textContent=names[view];$("menu-toggle").setAttribute("aria-expanded","false");document.querySelector(".sidebar").classList.remove("open");if(view==="builder")renderSelected();if(view==="history")renderRequestHistory();if(view==="forecast-history")renderForecastHistory();window.scrollTo({top:0,behavior:"smooth"});}
function row(f){const on=selected.has(f.id);return `<article class="fixture-row"><button class="fixture-open" data-detail="${escapeHTML(f.id)}" aria-label="View details for ${escapeHTML(f.home)} versus ${escapeHTML(f.away)}"><div class="fixture-main"><b>${escapeHTML(f.home)} <span style="color:#8294aa">vs</span> ${escapeHTML(f.away)}</b><small>${escapeHTML(f.competition)} · ${escapeHTML(f.country)} · ${escapeHTML(f.date)}</small></div></button><div class="fixture-meta">${escapeHTML(f.kickoff)} WAT<small>Kick-off</small></div><div class="fixture-status">${escapeHTML(f.status)}</div><button class="select-fixture ${on?"selected":""}" data-select="${escapeHTML(f.id)}">${on?"✓ Added":"+ Add to set"}</button></article>`;}
function filteredFixtures(){const q=$("fixture-search").value.trim().toLowerCase(),comp=$("competition-filter").value,country=$("country-filter").value,status=$("status-filter").value,date=$("date-filter").value;return DataProviders.fixture.list().filter(f=>(!q||[f.home,f.away,f.competition,f.country].join(" ").toLowerCase().includes(q))&&(!comp||f.competition===comp)&&(!country||f.country===country)&&(!status||f.status===status)&&(!date||f.date===date));}
function renderFixtures(){const list=filteredFixtures();$("all-fixtures").innerHTML=list.length?list.map(row).join(""):'<div class="empty-state">No sample fixtures match these filters.</div>';$("result-count").textContent=list.length+" sample fixtures";const detail=$("fixture-detail");if(!detail.hidden&&!list.some(f=>f.id===detail.dataset.fixtureId))detail.hidden=true;}
function renderSelected(){const list=fixtures.filter(f=>selected.has(f.id));$("selected-fixtures").innerHTML=list.length?list.map(row).join(""):'<div class="empty-state">No fixtures selected. Open Fixture Discovery and add fixtures to this research set.</div>';$("builder-total").textContent=list.length;$("builder-subtitle").textContent=list.length?list.length+" fixture(s) in this session.":"No fixtures selected yet.";$("slip-count").textContent=list.length;$("overview-selections").textContent=String(list.length).padStart(2,"0");}
function renderOverview(){$("overview-fixtures").innerHTML=fixtures.slice(0,3).map(row).join("");$("fixture-count").textContent=fixtures.length;}
function showDetail(id){const f=fixtures.find(item=>item.id===id);if(!f)return;const panel=$("fixture-detail");panel.dataset.fixtureId=id;panel.hidden=false;panel.innerHTML=`<div class="detail-heading"><div><span class="eyebrow">FIXTURE DETAILS · SAMPLE RECORD</span><h2>${escapeHTML(f.home)} vs ${escapeHTML(f.away)}</h2><p>${escapeHTML(f.competition)} · ${escapeHTML(f.country)}</p></div><button class="text-button" data-close-detail>Close ×</button></div><div class="detail-grid"><div><small>Date</small><b>${escapeHTML(f.date)}</b></div><div><small>Kick-off</small><b>${escapeHTML(f.kickoff)} WAT</b></div><div><small>Status</small><b>${escapeHTML(f.status)}</b></div><div><small>Venue (illustrative)</small><b>${escapeHTML(f.venue)}</b></div></div><p class="detail-warning">Illustrative sample only. Team, venue, competition, date and status are not verified fixture information.</p><button class="button button-primary" data-select="${escapeHTML(f.id)}">${selected.has(f.id)?"Remove from research set":"Add to research set"}</button>`;}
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
 try{const savedMarkets=JSON.parse(sessionStorage.getItem("omegaplus.market-assignments.v1")||"{}"),savedOrder=JSON.parse(sessionStorage.getItem("omegaplus.fixture-order.v1")||"[]");if(!savedMarkets||typeof savedMarkets!=="object"||Array.isArray(savedMarkets)||!Array.isArray(savedOrder))throw new Error("invalid_builder_state");marketAssignments=Object.fromEntries(Object.entries(savedMarkets).filter(([id,market])=>selected.has(id)&&allowedMarkets.has(market)));manualOrder=savedOrder.filter(id=>typeof id==="string"&&selected.has(id)&&fixtures.some(f=>f.id===id));}catch(_){marketAssignments={};manualOrder=[];}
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
function renderRequestHistory(){
 const list=requestLifecycle.list().sort((a,b)=>b.created_at.localeCompare(a.created_at)),host=$("request-history-list"),count=$("request-history-count");
 if(!host)return;
 if(count)count.textContent=String(list.length);
 host.innerHTML=list.length?list.map(record=>{
  const summary=record.request?.fixtures?.map(f=>f.home_team+" vs "+f.away_team).join(" · ")||"No fixture details";
  const actions=record.status==="prepared"?'<button class="text-button" data-request-download="'+record.request_id+'">Download again</button>':"";
  const cancel=["draft","validated","prepared","rejected"].includes(record.status)?'<button class="text-button" data-request-cancel="'+record.request_id+'">Cancel</button>':"";
  return '<article class="history-card"><div class="history-top"><div><b>'+escapeHistoryText(record.request_id)+'</b><small>'+escapeHistoryText(record.created_at)+' · '+escapeHistoryText(record.correlation_id)+'</small></div><span class="history-status status-'+record.status+'">'+record.status.replaceAll("_"," ")+'</span></div><p>'+escapeHistoryText(summary)+'</p><div class="history-actions"><button class="text-button" data-request-inspect="'+record.request_id+'">Inspect</button>'+actions+cancel+'</div></article>';
 }).join(""):'<div class="empty-state">No research requests have been prepared in this browser session.</div>';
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
 '<h3>Lifecycle events</h3><ol>'+record.events.map(e=>'<li>'+escapeHistoryText(e.type)+' · '+escapeHistoryText(e.at)+'</li>').join("")+'</ol>'+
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
$("refresh-request-history")?.addEventListener("click",renderRequestHistory);


// APP-20: provider-to-view handoff. This function only renders a supplied observation;
// it does not submit, poll, fetch, or manufacture forecast data.
window.renderOmegaForecastObservation=function(job){
 const target=$("forecast-response");
 if(!window.OmegaForecastResultView)return {ok:false,kind:"invalid",code:"renderer_unavailable"};
 return window.OmegaForecastResultView.mount(target,job);
};


// APP-21: validated observation history and model/result comparison.
let forecastHistoryStorage=null;
try{
 const store=window.sessionStorage;
 forecastHistoryStorage={getItem:key=>store.getItem(key),setItem:(key,value)=>store.setItem(key,value)};
}catch(_){}
const forecastHistory=window.OmegaForecastHistory?window.OmegaForecastHistory.createForecastHistory({storage:forecastHistoryStorage}):null;
function renderForecastHistory(){
 const host=$("forecast-history-list"),summary=$("forecast-history-summary");
 if(!host||!forecastHistory)return;
 const records=forecastHistory.list().slice().reverse(),stats=forecastHistory.summary();
 $("forecast-history-count").textContent=String(stats.total);
 $("forecast-history-storage").textContent=stats.persistence==="session"?"session storage":stats.persistence==="memory_fallback"?"memory fallback":"memory only";
 summary.innerHTML=Object.entries(stats.counts).filter(([,count])=>count>0).map(([state,count])=>'<span class="forecast-history-count"><small>'+escapeHTML(state.replaceAll("_"," "))+'</small><b>'+count+'</b></span>').join("")||'<span class="small-note">No observations recorded.</span>';
 host.innerHTML=records.length?records.map(item=>{
  const job=item.job,status=job.status;
  const detail=status==="completed"?'<small>Result '+escapeHTML(job.result.result_id)+' · '+escapeHTML(job.result.model.name)+' '+escapeHTML(job.result.model.version)+'</small>':status==="failed"?'<small>Failure: '+escapeHTML(job.error.code)+'</small>':status==="abstained"?'<small>Abstention: '+escapeHTML(job.abstention.reason_code)+'</small>':'<small>Awaiting terminal outcome</small>';
  const compare=records.filter(x=>x.job.request_id===job.request_id&&x.job.status==="completed").length>=2?'<button class="text-button" data-forecast-compare="'+escapeHTML(job.request_id)+'">Compare latest completed</button>':"";
  return '<article class="history-card forecast-observation-row"><div class="history-top"><div><b>'+escapeHTML(job.request_id)+'</b><small>Job '+escapeHTML(job.job_id)+' · '+escapeHTML(job.updated_at)+'</small></div><span class="history-status status-'+escapeHTML(status)+'">'+escapeHTML(status)+'</span></div>'+detail+'<small>Recorded locally: '+escapeHTML(item.recorded_at)+'</small><div class="history-actions">'+compare+'</div></article>';
 }).join(""):'<div class="empty-state">No validated forecast observations have been recorded in this tab.</div>';
}
function renderForecastComparison(requestId){
 const panel=$("forecast-comparison"),diff=forecastHistory&&forecastHistory.compare(requestId);
 if(!panel)return;
 panel.hidden=false;
 if(!diff||!diff.ok){panel.innerHTML='<h2>Comparison unavailable</h2><p>'+escapeHTML(diff?.code||"history_unavailable")+'</p>';return;}
 const model='<div class="forecast-compare-meta"><div><small>Earlier model</small><b>'+escapeHTML(diff.model.before.name)+' '+escapeHTML(diff.model.before.version)+'</b><small>'+escapeHTML(diff.model.before.calibration)+'</small></div><div><small>Latest model</small><b>'+escapeHTML(diff.model.after.name)+' '+escapeHTML(diff.model.after.version)+'</b><small>'+escapeHTML(diff.model.after.calibration)+'</small></div></div>';
 const fixtures=diff.fixtures.map(f=>{
  if(f.status!=="compared")return '<article class="forecast-compare-card"><h4>'+escapeHTML(f.fixture_id)+'</h4><p>Fixture '+escapeHTML(f.status)+'; no market deltas calculated.</p></article>';
  const markets=f.markets.map(m=>{
   if(m.status!=="compared")return '<div class="forecast-compare-market"><b>'+escapeHTML(m.market_key)+'</b><p>Market '+escapeHTML(m.status)+'; no deltas calculated.</p></div>';
   const probs=m.probabilities.map(p=>'<li><span>'+escapeHTML(p.key)+'</span><b>'+(p.delta===null?'Not comparable':(p.delta>0?'+':'')+(p.delta*100).toFixed(1)+' percentage points')+'</b><small>'+(p.before===null||p.after===null?'Missing in one snapshot':(p.before*100).toFixed(1)+'% → '+(p.after*100).toFixed(1)+'%')+'</small></li>').join("");
   const confidence=m.confidence.status==="compared"?(m.confidence.delta>0?'+':'')+(m.confidence.delta*100).toFixed(1)+' points':'Not comparable';
   return '<div class="forecast-compare-market"><h5>'+escapeHTML(m.market_key)+'</h5><ul>'+probs+'</ul><p>Confidence change: <b>'+escapeHTML(confidence)+'</b></p><p>Uncertainty: '+escapeHTML(m.uncertainty.before)+' → '+escapeHTML(m.uncertainty.after)+'</p><p>Selected outcome: '+escapeHTML(m.selected_outcome.before)+' → '+escapeHTML(m.selected_outcome.after)+'</p></div>';
  }).join("");
  return '<article class="forecast-compare-card"><h4>Fixture '+escapeHTML(f.fixture_id)+'</h4>'+markets+'</article>';
 }).join("");
 panel.innerHTML='<div class="section-heading"><div><h2>Snapshot comparison</h2><p>'+escapeHTML(diff.older.updated_at)+' → '+escapeHTML(diff.newer.updated_at)+'</p></div></div>'+model+'<p>Data timestamps: '+escapeHTML(diff.provenance.before_data_as_of)+' → '+escapeHTML(diff.provenance.after_data_as_of)+'</p><p class="small-note">Only matching supplied values are compared. Deltas are descriptive changes, not evidence of model accuracy or improvement.</p>'+fixtures;
}
window.recordOmegaForecastObservation=function(job){
 if(!forecastHistory)return {ok:false,code:"history_unavailable"};
 const result=forecastHistory.append(job);
 if(result.ok){renderForecastHistory();const feedback=$("forecast-history-feedback");if(feedback)feedback.textContent=result.duplicate?"This observation was already recorded.":"Validated observation recorded locally; no network request was made.";}
 else{const feedback=$("forecast-history-feedback");if(feedback)feedback.textContent="Observation rejected: "+result.code;}
 return result;
};
$("refresh-forecast-history")?.addEventListener("click",renderForecastHistory);
document.addEventListener("click",event=>{
 const compare=event.target.closest("[data-forecast-compare]");
 if(compare)renderForecastComparison(compare.dataset.forecastCompare);
});
renderForecastHistory();
