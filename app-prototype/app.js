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
// APP-7: normalized fixture contract. Validation never upgrades provenance or verification.
const FIXTURE_STATUSES=new Set(["scheduled","live","completed","postponed","cancelled","abandoned"]);
function validateFixtureRecord(f,{now=Date.now(),maxAgeMs=6*60*60*1000}={}){
 const issues=[];
 const required=["id","home","away","competition","country","date","kickoff","time_zone","status","source_id","source_name"];
 for(const key of required)if(typeof f?.[key]!=="string"||!f[key].trim())issues.push("required_"+key);
 if(typeof f?.home==="string"&&typeof f?.away==="string"&&f.home.trim().toLowerCase()===f.away.trim().toLowerCase())issues.push("teams_must_differ");
 if(typeof f?.date==="string"&&!/^\\d{4}-\\d{2}-\\d{2}$/.test(f.date))issues.push("invalid_kickoff_date");
 else if(typeof f?.date==="string"){const d=new Date(f.date+"T00:00:00Z");if(Number.isNaN(d.getTime())||d.toISOString().slice(0,10)!==f.date)issues.push("invalid_kickoff_date");}
 if(typeof f?.kickoff==="string"&&!/^([01]\\d|2[0-3]):[0-5]\\d$/.test(f.kickoff))issues.push("invalid_kickoff_time");
 try{if(typeof f?.time_zone==="string"&&new Intl.DateTimeFormat("en",{timeZone:f.time_zone}).resolvedOptions().timeZone!==f.time_zone)issues.push("invalid_time_zone");}catch(_){issues.push("invalid_time_zone");}
 if(!FIXTURE_STATUSES.has(f?.status))issues.push("invalid_fixture_status");
 if(typeof f?.verified!=="boolean")issues.push("verification_flag_required");
 if(typeof f?.live!=="boolean")issues.push("live_flag_required");
 if(f?.as_of!==null&&f?.as_of!==undefined&&(typeof f.as_of!=="string"||Number.isNaN(Date.parse(f.as_of))))issues.push("invalid_source_timestamp");
 if(issues.length)return {status:"invalid",issues};
 if(!f.as_of)return {status:"freshness_unknown",issues:["source_timestamp_missing"]};
 const age=now-Date.parse(f.as_of);
 if(age<0)return {status:"invalid",issues:["source_timestamp_in_future"]};
 if(age>maxAgeMs)return {status:"stale",issues:["source_data_stale"]};
 return {status:f.verified?"valid_verified":"valid_unverified",issues:[]};
}
function validateFixtureCatalogue(records,options={}){
 const seen=new Set(),duplicateIds=new Set();
 records.forEach(f=>{if(seen.has(f.id))duplicateIds.add(f.id);seen.add(f.id);});
 return records.map(f=>{const result=validateFixtureRecord(f,options);if(duplicateIds.has(f.id))return {fixture:f,...result,status:"invalid",issues:[...result.issues,"duplicate_fixture_id"]};return {fixture:f,...result};});
}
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
const names={overview:"Overview",fixtures:"Fixtures",predictions:"Prediction Centre",builder:"Multi-Match Builder",command:"Command Centre"},storeKey="omegaplus.research-set.v1";
function loadSelection(){try{const saved=JSON.parse(sessionStorage.getItem(storeKey)||"[]");saved.filter(id=>fixtures.some(f=>f.id===id)).forEach(id=>selected.add(id));}catch(_){try{sessionStorage.removeItem(storeKey);}catch(__){}}}
function saveSelection(){try{sessionStorage.setItem(storeKey,JSON.stringify([...selected]));}catch(_){}}
function go(view){if(!names[view])return;document.querySelectorAll(".view").forEach(x=>x.classList.toggle("active",x.id==="view-"+view));document.querySelectorAll(".nav-item").forEach(x=>x.classList.toggle("active",x.dataset.view===view));$("page-name").textContent=names[view];$("menu-toggle").setAttribute("aria-expanded","false");document.querySelector(".sidebar").classList.remove("open");if(view==="builder")renderSelected();window.scrollTo({top:0,behavior:"smooth"});}
function row(f){const on=selected.has(f.id);return `<article class="fixture-row"><button class="fixture-open" data-detail="${f.id}" aria-label="View details for ${f.home} versus ${f.away}"><div class="fixture-main"><b>${f.home} <span style="color:#8294aa">vs</span> ${f.away}</b><small>${f.competition} · ${f.country} · ${f.date}</small></div></button><div class="fixture-meta">${f.kickoff} WAT<small>Kick-off</small></div><div class="fixture-status">${f.status}</div><button class="select-fixture ${on?"selected":""}" data-select="${f.id}">${on?"✓ Added":"+ Add to set"}</button></article>`;}
function filteredFixtures(){const q=$("fixture-search").value.trim().toLowerCase(),comp=$("competition-filter").value,country=$("country-filter").value,status=$("status-filter").value,date=$("date-filter").value;return DataProviders.fixture.list().filter(f=>(!q||[f.home,f.away,f.competition,f.country].join(" ").toLowerCase().includes(q))&&(!comp||f.competition===comp)&&(!country||f.country===country)&&(!status||f.status===status)&&(!date||f.date===date));}
function renderFixtures(){const list=filteredFixtures();$("all-fixtures").innerHTML=list.length?list.map(row).join(""):'<div class="empty-state">No sample fixtures match these filters.</div>';$("result-count").textContent=list.length+" sample fixtures";const detail=$("fixture-detail");if(!detail.hidden&&!list.some(f=>f.id===detail.dataset.fixtureId))detail.hidden=true;}
function renderSelected(){const list=fixtures.filter(f=>selected.has(f.id));$("selected-fixtures").innerHTML=list.length?list.map(row).join(""):'<div class="empty-state">No fixtures selected. Open Fixture Discovery and add fixtures to this research set.</div>';$("builder-total").textContent=list.length;$("builder-subtitle").textContent=list.length?list.length+" fixture(s) in this session.":"No fixtures selected yet.";$("slip-count").textContent=list.length;$("overview-selections").textContent=String(list.length).padStart(2,"0");}
function renderOverview(){$("overview-fixtures").innerHTML=fixtures.slice(0,3).map(row).join("");$("fixture-count").textContent=fixtures.length;}
function showDetail(id){const f=fixtures.find(item=>item.id===id);if(!f)return;const panel=$("fixture-detail");panel.dataset.fixtureId=id;panel.hidden=false;panel.innerHTML=`<div class="detail-heading"><div><span class="eyebrow">FIXTURE DETAILS · SAMPLE RECORD</span><h2>${f.home} vs ${f.away}</h2><p>${f.competition} · ${f.country}</p></div><button class="text-button" data-close-detail>Close ×</button></div><div class="detail-grid"><div><small>Date</small><b>${f.date}</b></div><div><small>Kick-off</small><b>${f.kickoff} WAT</b></div><div><small>Status</small><b>${f.status}</b></div><div><small>Venue (illustrative)</small><b>${f.venue}</b></div></div><p class="detail-warning">Illustrative sample only. Team, venue, competition, date and status are not verified fixture information.</p><button class="button button-primary" data-select="${f.id}">${selected.has(f.id)?"Remove from research set":"Add to research set"}</button>`;}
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
  const unavailable=DataProviders.forecast.getStatus();
  status.innerHTML=`<b>Blocked — ${unavailable.message||"forecast provider unavailable"}</b><span>Selected fixture: ${f?f.home+" vs "+f.away:"Not selected"}</span><span>Market key: ${market}</span><span>Provider status: ${unavailable.status}. No request was sent; no forecast values exist.</span>`;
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
 try{marketAssignments=JSON.parse(sessionStorage.getItem("omegaplus.market-assignments.v1")||"{}");manualOrder=JSON.parse(sessionStorage.getItem("omegaplus.fixture-order.v1")||"[]");}catch(_){marketAssignments={};manualOrder=[];}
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
  const assigned=marketAssignments[f.id]||"";
  const options=marketOptions.map(([key,label])=>`<option value="${key}" ${assigned===key?"selected":""}>${label}</option>`).join("");
  return `<article class="builder-fixture-card"><div class="builder-fixture-top"><div><b>${f.home} vs ${f.away}</b><small>${f.competition} · ${f.country} · ${f.date} · ${f.kickoff} WAT</small></div><span class="sample-chip">SAMPLE</span></div><div class="builder-fixture-controls"><label>Market<select class="wide-select fixture-market" data-market-fixture="${f.id}"><option value="">Choose a market</option>${options}</select></label><div class="order-controls"><button class="icon-control" data-move-up="${f.id}" ${index===0?"disabled":""} aria-label="Move fixture up">↑</button><button class="icon-control" data-move-down="${f.id}" ${index===list.length-1?"disabled":""} aria-label="Move fixture down">↓</button><button class="text-button remove-fixture" data-remove-fixture="${f.id}">Remove</button></div></div></article>`;
 }).join(""):'<div class="empty-state">No fixtures selected. Add fixtures from Fixture Discovery.</div>';
 $("builder-total").textContent=list.length;$("builder-subtitle").textContent=list.length?list.length+" fixture(s) in this research set.":"No fixtures selected yet.";
 $("slip-count").textContent=list.length;$("overview-selections").textContent=String(list.length).padStart(2,"0");
 $("unique-fixture-count").textContent=new Set(list.map(f=>f.id)).size;
 $("market-assignment-count").textContent=list.filter(f=>marketAssignments[f.id]).length;
 $("unverified-fixture-count").textContent=list.length;
}
function toggle(id){
 if(!fixtures.some(f=>f.id===id))return;
 if(selected.has(id)){selected.delete(id);manualOrder=manualOrder.filter(x=>x!==id);delete marketAssignments[id];}
 else{selected.add(id);manualOrder.push(id);}
 persistBuilderState();renderFixtures();renderSelected();renderOverview();
 if($("fixture-detail").dataset.fixtureId===id)showDetail(id);
}
function validateResearchSet(){
 const list=orderedSelection(),missing=list.filter(f=>!marketAssignments[f.id]),duplicates=list.length-new Set(list.map(f=>f.id)).size;
 const box=$("builder-validation");
 if(!list.length){box.className="request-status blocked";box.textContent="Cannot validate an empty research set. Add at least one fixture.";return;}
 if(missing.length||duplicates){box.className="request-status blocked";box.textContent=`Validation incomplete: ${missing.length} fixture(s) have no market; ${duplicates} duplicate fixture(s) detected.`;return;}
 box.className="request-status blocked";box.textContent="Structure valid for local research export. Forecast submission remains blocked: sample fixtures are unverified and no production API is connected.";
}
function moveFixture(id,direction){
 const index=manualOrder.indexOf(id),next=index+direction;
 if(index<0||next<0||next>=manualOrder.length)return;
 [manualOrder[index],manualOrder[next]]=[manualOrder[next],manualOrder[index]];
 persistBuilderState();$("builder-sort").value="manual";renderSelected();
}
function exportResearchSet(){
 const list=orderedSelection(),missing=list.filter(f=>!marketAssignments[f.id]);
 if(!list.length||missing.length){$("export-status").textContent=!list.length?"Export blocked: add at least one fixture.":"Export blocked: assign a market to every selected fixture.";return;}
 const payload={schema_version:"omegaplus.research-set.v1",record_type:"research_only_not_betting_slip",created_at:new Date().toISOString(),source:"static_app_prototype_sample_data",submission_enabled:false,fixtures:list.map(f=>({fixture_id:f.id,home_team:f.home,away_team:f.away,competition:f.competition,country:f.country,kickoff_date:f.date,kickoff_time:f.kickoff,time_zone:"Africa/Lagos",fixture_status:f.status,market_key:marketAssignments[f.id],data_verified:false})),validation:{unique_fixture_count:new Set(list.map(f=>f.id)).size,market_assignments_complete:true,fixtures_verified:false,forecast_api_connected:false}};
 const blob=new Blob([JSON.stringify(payload,null,2)],{type:"application/json"}),url=URL.createObjectURL(blob),link=document.createElement("a");
 link.href=url;link.download="omegaplus-research-set.json";document.body.appendChild(link);link.click();link.remove();URL.revokeObjectURL(url);
 $("export-status").textContent="JSON research export created. It contains unverified sample data and cannot be submitted as a live forecast request.";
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
