"""Authenticated, dependency-free competition coverage admin interface."""

from __future__ import annotations


def render_competition_admin_console(nonce: str) -> str:
    """Render the read-only admin console with a request-scoped CSP nonce."""
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>OMEGAPLUS · Competition Coverage</title>
<style nonce="__NONCE__">
:root{font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;color:#e8edf5;background:#0b1220;font-synthesis:none}
*{box-sizing:border-box}body{margin:0;min-width:320px}header{padding:26px clamp(18px,4vw,48px);border-bottom:1px solid #243047;background:#101a2b}
.brand{font-size:12px;letter-spacing:.16em;color:#91a6c5;font-weight:700}h1{font-size:clamp(23px,3vw,34px);margin:10px 0 5px}header p,.muted{color:#9aabc3;margin:0;font-size:14px}
main{max-width:1500px;margin:auto;padding:24px clamp(14px,3vw,36px) 48px}
.toolbar,.panel,.metric{background:#111c2e;border:1px solid #263650;border-radius:12px}
.toolbar{padding:16px;display:grid;grid-template-columns:repeat(6,minmax(120px,1fr));gap:10px;align-items:end}
label{display:grid;gap:6px;color:#a9bad2;font-size:12px}input,select,button{font:inherit;border-radius:8px;border:1px solid #344761;background:#0b1525;color:#e8edf5;padding:10px;min-width:0}
button{cursor:pointer;background:#214b82;border-color:#3567a5;font-weight:650}button.secondary{background:#17263b;border-color:#344761}
button:disabled{opacity:.45;cursor:not-allowed}
.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0}
.metric{padding:16px}.metric span{display:block;color:#9aabc3;font-size:12px}.metric strong{display:block;font-size:27px;margin-top:7px;font-variant-numeric:tabular-nums}
.columns{display:grid;grid-template-columns:1fr 1fr;gap:12px}.panel{padding:17px;margin-bottom:14px;min-width:0}
h2{font-size:16px;margin:0 0 13px}.chips{display:flex;flex-wrap:wrap;gap:8px}.chip{padding:7px 9px;border:1px solid #334761;border-radius:8px;color:#b9c9dd;font-size:12px}
.warning{border-color:#775a2b;background:#2a2115;color:#f3d49b}
.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px;white-space:nowrap}th,td{text-align:left;padding:11px 10px;border-bottom:1px solid #263650}th{color:#9aabc3;font-weight:600}td{color:#dce5f1}.status{color:#f2c879}.good{color:#8bd5ad}
.pagination{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:14px}.error{color:#ffaaa5}.notice{color:#a9bad2;font-size:12px;margin-top:12px}
.ingestion-toolbar{display:grid;grid-template-columns:2fr 2fr 1fr auto;gap:10px;align-items:end;margin-bottom:12px}
.run-id{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;color:#b9c9dd}.fresh{color:#8bd5ad}.stale,.clock-skew{color:#f3d49b}.terminal{color:#9aabc3}
.poll-toolbar{display:grid;grid-template-columns:1.3fr 1.3fr 1.3fr 1fr 1fr auto;gap:10px;align-items:end;margin-bottom:12px}.poll-summary{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.poll-error{color:#ffaaa5} .incident-toolbar{margin-top:16px}.incident-detail{margin-top:12px}.incident-event{margin:8px 0}
.incident-id{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;color:#9cc8ff;background:transparent;border:0;padding:0;text-decoration:underline;cursor:pointer}
@media(max-width:900px){.poll-toolbar{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:600px){.poll-toolbar{grid-template-columns:1fr 1fr}}
@media(max-width:600px){.ingestion-toolbar{grid-template-columns:1fr 1fr}}
@media(max-width:900px){.toolbar{grid-template-columns:repeat(3,minmax(0,1fr))}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.toolbar{grid-template-columns:repeat(2,minmax(0,1fr))}.columns{grid-template-columns:1fr}.pagination{align-items:flex-start;flex-direction:column}}
</style>
</head>
<body>
<header><div class="brand">OMEGAPLUS · CONTROL PLANE</div><h1>Competition coverage</h1><p>Global catalogue inventory and declared evidence status. This is not a prediction-readiness dashboard.</p></header>
<main>
<section class="toolbar" aria-label="Competition filters">
<label>Sport ID<input id="sport" placeholder="e.g. football"></label>
<label>Country code<input id="country" maxlength="3" placeholder="e.g. GB"></label>
<label>Gender<select id="gender"><option value="">All</option><option value="men">Men</option><option value="women">Women</option><option value="mixed">Mixed</option><option value="unspecified">Unspecified</option></select></label>
<label>Age group<select id="age"><option value="">All</option><option value="senior">Senior</option><option value="youth">Youth</option><option value="unspecified">Unspecified</option></select></label>
<label>Coverage<select id="coverage"><option value="">All</option><option value="registered">Registered</option><option value="discovered">Discovered</option><option value="tracked">Tracked</option><option value="integrated">Integrated</option><option value="research_eligible">Research eligible</option></select></label>
<label>Rows per page<select id="limit"><option>25</option><option selected>50</option><option>100</option><option>250</option><option>500</option></select></label>
<div><button id="apply">Apply filters</button></div><div><button class="secondary" id="reset">Reset</button></div>
</section>
<p id="message" class="notice" role="status" aria-live="polite">Loading competition registry…</p>
<section class="panel" aria-label="Registry storage diagnostics">
<h2>Registry storage diagnostics</h2>
<div id="registry-health" class="chips"><span class="muted">Checking SQLite integrity and required capabilities…</span></div>
<p id="registry-health-note" class="notice">Storage diagnostics do not establish provider health, data freshness, production readiness or prediction readiness.</p>
</section>
<section class="panel" aria-label="Fixture ingestion runs">
<h2>Fixture ingestion runs</h2>
<div class="ingestion-toolbar">
<label>Sport ID<input id="ingestion-sport" placeholder="e.g. football"></label>
<label>Source<input id="ingestion-source" placeholder="e.g. api-football-fixtures"></label>
<label>Rows<select id="ingestion-limit"><option>10</option><option selected>25</option><option>50</option><option>100</option></select></label>
<div><button id="ingestion-apply">Refresh runs</button></div>
</div>
<p id="ingestion-message" class="notice" role="status" aria-live="polite">Checking persisted ingestion events…</p>
<div class="table-wrap"><table><thead><tr><th>Run ID</th><th>Sport</th><th>Source</th><th>Status</th><th>Latest event (UTC)</th><th>Activity freshness</th><th>Age (s)</th><th>Received</th><th>Parsed</th><th>Accepted</th><th>Rejected</th><th>Quarantined</th><th>Events</th></tr></thead><tbody id="ingestion-rows"><tr><td colspan="13" class="muted">Waiting for ingestion event store…</td></tr></tbody></table></div>
<div class="pagination"><span id="ingestion-page-label" class="muted">Page —</span><div><button class="secondary" id="ingestion-prev">Previous</button> <button id="ingestion-next">Next</button></div></div>
<p class="notice">This panel displays persisted ingestion events only. “Running” means the latest stored event is started/progress; freshness measures event recency only and does not prove worker liveness, provider connectivity, complete fixture coverage or prediction readiness.</p>
</section>
<section class="panel" aria-label="Result-poll evidence">
<h2>Result-poll evidence ledger</h2>
<div class="poll-toolbar">
<label>Provider ID<input id="poll-provider" placeholder="Provider identifier"></label>
<label>Provider fixture ID<input id="poll-fixture" placeholder="Provider fixture identifier"></label>
<label>Canonical fixture ID<input id="poll-canonical" placeholder="Canonical fixture identifier"></label>
<label>Result state<select id="poll-state"><option value="">All states</option><option>not_settled</option><option>completed</option><option>corrected</option><option>postponed</option><option>abandoned</option><option>unknown</option><option>poll_error</option></select></label>
<label>Collection kind<select id="poll-kind"><option value="">All collection types</option><option>prospective</option><option>historical_backfill</option></select></label>
<div><button id="poll-apply">Refresh ledger</button></div>
</div>
<div id="poll-summary" class="poll-summary"><span class="chip">Waiting for result-poll ledger…</span></div>
<p id="poll-interval" class="notice">Availability interval is shown only when both provider and provider-fixture identifiers are specified.</p>
<p id="poll-message" class="notice" role="status" aria-live="polite">Checking persisted result-poll attempts…</p>
<div class="table-wrap"><table><thead><tr><th>Poll ID</th><th>Logical attempt key</th><th>Provider / fixture</th><th>Canonical fixture</th><th>Request started (UTC)</th><th>Response received (UTC)</th><th>Append started (UTC)</th><th>Elapsed (ns)</th><th>HTTP</th><th>Result state</th><th>Collection</th><th>Payload SHA-256</th><th>Error</th><th>Provenance</th></tr></thead><tbody id="poll-rows"><tr><td colspan="14" class="muted">Waiting for result-poll evidence store…</td></tr></tbody></table></div>
<div class="pagination"><span id="poll-page-label" class="muted">Page —</span><div><button class="secondary" id="poll-prev">Previous</button> <button id="poll-next">Next</button></div></div>
<p class="notice">Poll response receipt is a local observation, not provider publication time. The first observed completed response is only an upper bound on availability. Historical backfill records are not used to calculate prospective intervals. This ledger does not authorize chronological training eligibility.</p>
</section>
<section class="panel" aria-label="Operational incident ledger">
<h2>Operational incident ledger</h2>
<div class="poll-toolbar">
<label>Incident status<select id="incident-status"><option value="">All statuses</option><option>open</option><option>acknowledged</option><option>mitigated</option><option>resolved</option></select></label>
<label>Severity<select id="incident-severity"><option value="">All severities</option><option>critical</option><option>high</option><option>medium</option><option>low</option></select></label>
<label>Category<select id="incident-category"><option value="">All categories</option><option>provider</option><option>ingestion</option><option>data_quality</option><option>result_poll</option><option>worker</option><option>security</option><option>infrastructure</option><option>other</option></select></label>
<label>Source<input id="incident-source" placeholder="Exact source identifier"></label>
<label>Rows<select id="incident-limit"><option>10</option><option selected>25</option><option>50</option><option>100</option></select></label>
<div><button id="incident-apply">Refresh incidents</button></div>
</div>
<p id="incident-message" class="notice" role="status" aria-live="polite">Checking persisted incident events…</p>
<div class="table-wrap"><table><thead><tr><th>Incident ID</th><th>Status</th><th>Severity</th><th>Category</th><th>Source</th><th>Scope</th><th>Latest event (UTC)</th><th>Events</th><th>Actor</th></tr></thead><tbody id="incident-rows"><tr><td colspan="9" class="muted">Waiting for incident event store…</td></tr></tbody></table></div>
<div class="pagination"><span id="incident-page-label" class="muted">Page —</span><div><button class="secondary" id="incident-prev">Previous</button> <button id="incident-next">Next</button></div></div>
<div class="ingestion-toolbar incident-toolbar">
<label>Incident ID<input id="incident-detail-id" placeholder="Open an incident history"></label>
<div><button class="secondary" id="incident-detail-load">Load event history</button></div>
</div>
<div id="incident-detail" class="panel incident-detail"><span class="muted">Select an incident to inspect its immutable event history.</span></div>
<p class="notice">These are operator/integration-supplied incident records, not automatically detected incidents or inferred system health. Mitigation and resolution events require evidence references. Occurrence timestamps are caller-supplied evidence, not database commit timestamps. This panel does not page responders or alter incident records.</p>
</section>
<section class="metrics" aria-label="Summary metrics">
<div class="metric"><span>Matching competitions</span><strong id="total">—</strong></div>
<div class="metric"><span>Returned this page</span><strong id="returned">—</strong></div>
<div class="metric"><span>Provider references</span><strong id="providers">—</strong></div>
<div class="metric"><span>Evidence gaps (this page)</span><strong id="gaps">—</strong></div>
</section>
<div class="columns">
<section class="panel"><h2>Coverage levels · current page</h2><div id="levels" class="chips"><span class="muted">—</span></div></section>
<section class="panel"><h2>Evidence gaps · current page</h2><div id="gap-list" class="chips"><span class="muted">—</span></div></section>
</div>
<section class="panel"><h2>Competition registry</h2><div class="table-wrap"><table><thead><tr><th>Competition</th><th>Sport</th><th>Country</th><th>Gender</th><th>Age</th><th>Scope</th><th>Coverage</th><th>Providers</th><th>Seasons</th><th>Markets</th><th>Evidence gaps</th></tr></thead><tbody id="rows"><tr><td colspan="11" class="muted">Waiting for registry data…</td></tr></tbody></table></div>
<div class="pagination"><span id="page-label" class="muted">Page —</span><div><button class="secondary" id="prev">Previous</button> <button id="next">Next</button></div></div>
<p class="notice">All dimension and evidence-gap summaries are scoped to the returned page. Catalogue registration does not prove fixture completeness, provider entitlement, data rights, chronological eligibility or prediction readiness.</p></section>
</main>
<script nonce="__NONCE__">
"use strict";
const byId=id=>document.getElementById(id);
let offset=0,total=0,limit=50;
let ingestionOffset=0,ingestionLimit=25;
const number=n=>Number(n||0).toLocaleString();
function setText(id,value){byId(id).textContent=value}
function chips(id,values,warning=false){
 const root=byId(id);root.replaceChildren();
 const entries=Object.entries(values||{});
 if(!entries.length){const span=document.createElement("span");span.className="muted";span.textContent="No entries";root.append(span);return}
 for(const [name,count] of entries){const span=document.createElement("span");span.className="chip"+(warning?" warning":"");span.textContent=name.replaceAll("_"," ")+": "+number(count);root.append(span)}
}
function filters(){
 const result={};
 for(const [id,key] of [["sport","sport_id"],["country","country_code"],["gender","gender"],["age","age_group"],["coverage","coverage_level"]]){
  const value=byId(id).value.trim();if(value)result[key]=value;
 }
 return result;
}
async function loadHealth(){
 const root=byId("registry-health");
 try{
  const response=await fetch("/api/v1/admin/competition-registry-health",{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  root.replaceChildren();
  const status=document.createElement("span");status.className="chip"+(data.status==="healthy"?"":" warning");status.textContent="Store: "+data.status;root.append(status);
  for(const [name,ok] of Object.entries(data.checks||{})){
   const chip=document.createElement("span");chip.className="chip"+(ok?"":" warning");chip.textContent=name.replaceAll("_"," ")+": "+(ok?"OK":"FAILED");root.append(chip);
  }
  if((data.missing_indexes||[]).length){const missing=document.createElement("span");missing.className="chip warning";missing.textContent="Missing indexes: "+data.missing_indexes.join(", ");root.append(missing)}
  setText("registry-health-note","Journal mode: "+data.journal_mode+". SQLite diagnostics only; not production readiness.");
 }catch(error){
  root.replaceChildren();const chip=document.createElement("span");chip.className="chip warning";chip.textContent="Health diagnostics unavailable: "+error.message;root.append(chip);
  setText("registry-health-note","Registry storage health could not be established.");
 }
}
async function loadIngestion(){
 ingestionLimit=Number(byId("ingestion-limit").value);
 const params=new URLSearchParams({limit:String(ingestionLimit),offset:String(ingestionOffset),freshness_threshold_seconds:"900"});
 const sport=byId("ingestion-sport").value.trim();
 const source=byId("ingestion-source").value.trim();
 if(sport)params.set("sport_id",sport);
 if(source)params.set("source",source);
 setText("ingestion-message","Loading persisted ingestion events…");
 byId("ingestion-apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/ingestion-runs?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  const items=data.items||[];
  const body=byId("ingestion-rows");body.replaceChildren();
  for(const item of items){
   const tr=document.createElement("tr");
   const counters=item.counters||{};
   const values=[item.run_id,item.scope?.sport_id||"—",item.source,item.status,item.latest_event_at_utc||"—",item.activity_freshness||"unknown",item.activity_age_seconds??"—",counters.records_received??0,counters.records_parsed??0,counters.records_accepted??0,counters.records_rejected??0,counters.records_quarantined??0,item.event_count??0];
   for(let i=0;i<values.length;i++){
    const td=document.createElement("td");td.textContent=String(values[i]);
    if(i===0)td.className="run-id";
    if(i===3)td.className=item.status==="completed"?"good":item.status==="failed"?"error":"status";
    if(i===5)td.className=item.activity_freshness||"status";
    tr.append(td);
   }
   body.append(tr);
  }
  if(!items.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=13;td.className="muted";td.textContent="No persisted ingestion runs match these filters.";tr.append(td);body.append(tr)}
  const total=Number(data.total||0);
  setText("ingestion-message",number(total)+" persisted ingestion runs. "+number(data.returned)+" returned on this page.");
  const page=Math.floor(ingestionOffset/ingestionLimit)+1;
  const pages=Math.max(1,Math.ceil(total/ingestionLimit));
  setText("ingestion-page-label","Page "+page+" of "+pages+" · full filtered total");
  byId("ingestion-prev").disabled=ingestionOffset===0;
  byId("ingestion-next").disabled=ingestionOffset+Number(data.returned||0)>=total;
 }catch(error){
  setText("ingestion-message","Ingestion event store unavailable: "+error.message);
  byId("ingestion-message").className="notice error";
  const body=byId("ingestion-rows");body.replaceChildren();
  const tr=document.createElement("tr"),td=document.createElement("td");
  td.colSpan=13;td.className="muted";td.textContent="No authoritative ingestion run data is currently available.";
  tr.append(td);body.append(tr);
  setText("ingestion-page-label","Page —");
  byId("ingestion-prev").disabled=true;byId("ingestion-next").disabled=true;
 }finally{byId("ingestion-apply").disabled=false}
}
let pollOffset=0,pollLimit=25;
async function loadPolls(){
 pollLimit=25;
 const params=new URLSearchParams({limit:String(pollLimit),offset:String(pollOffset)});
 const provider=byId("poll-provider").value.trim();
 const fixture=byId("poll-fixture").value.trim();
 const canonical=byId("poll-canonical").value.trim();
 const state=byId("poll-state").value;
 const kind=byId("poll-kind").value;
 if(provider)params.set("provider_id",provider);
 if(fixture)params.set("provider_fixture_id",fixture);
 if(canonical)params.set("canonical_fixture_id",canonical);
 if(state)params.set("result_state",state);
 if(kind)params.set("collection_kind",kind);
 setText("poll-message","Loading persisted result-poll attempts…");
 byId("poll-apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/result-poll-attempts?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  const summary=byId("poll-summary");summary.replaceChildren();
  const entries=[["Matching attempts",data.total],["Returned",data.returned],...Object.entries(data.state_counts||{}).map(([key,value])=>[key,value])];
  for(const [name,value] of entries){const chip=document.createElement("span");chip.className="chip";chip.textContent=name.replaceAll("_"," ")+": "+number(value);summary.append(chip)}
  const interval=data.availability_interval;
  if(interval){
   const pieces=["Last not-settled observed: "+(interval.last_not_settled_observed_at_utc||"—"),"First completed observed: "+(interval.first_completed_observed_at_utc||"—"),"Observed interval (s): "+(interval.interval_seconds??"—"),"Upper bound only: "+String(interval.first_completed_is_upper_bound)];
   setText("poll-interval",pieces.join(" · "));
  }else{
   setText("poll-interval","Availability interval requires both provider ID and provider-fixture ID. It represents observed polling bounds, not provider publication time.");
  }
  const body=byId("poll-rows");body.replaceChildren();
  for(const item of data.items||[]){
   const tr=document.createElement("tr");
   const values=[item.poll_id,item.logical_attempt_key||"—",item.provider_id+" / "+item.provider_fixture_id,item.canonical_fixture_id||"—",item.request_started_at_utc,item.response_received_at_utc,item.ledger_append_started_at_utc,item.transport_elapsed_ns??"—",item.http_status??"—",item.result_state,item.collection_kind,item.raw_payload_sha256||"—",item.error_code||"—",item.provenance_valid===false?"Invalid or unapproved provenance":JSON.stringify(item.provenance||{})];
   for(let i=0;i<values.length;i++){const td=document.createElement("td");td.textContent=String(values[i]??"—");if(i===0||i===1)td.className="run-id";if(i===9)td.className=item.result_state==="completed"?"good":item.result_state==="poll_error"?"error":"status";tr.append(td)}
   body.append(tr);
  }
  if(!body.children.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=14;td.className="muted";td.textContent="No persisted result-poll attempts match these filters.";tr.append(td);body.append(tr)}
  const total=Number(data.total||0),returned=Number(data.returned||0);
  setText("poll-message",number(total)+" persisted attempts; "+number(returned)+" returned on this page.");
  const page=Math.floor(pollOffset/pollLimit)+1,pages=Math.max(1,Math.ceil(total/pollLimit));
  setText("poll-page-label","Page "+page+" of "+pages+" · filtered total");
  byId("poll-prev").disabled=pollOffset===0;
  byId("poll-next").disabled=pollOffset+returned>=total;
 }catch(error){
  setText("poll-message","Result-poll ledger unavailable: "+error.message);
  byId("poll-message").className="notice poll-error";
  const body=byId("poll-rows");body.replaceChildren();
  const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=14;td.className="muted";td.textContent="No authoritative result-poll evidence is currently available.";tr.append(td);body.append(tr);
  setText("poll-page-label","Page —");byId("poll-prev").disabled=true;byId("poll-next").disabled=true;
 }finally{byId("poll-apply").disabled=false}
}
let incidentOffset=0,incidentLimit=25;
async function loadIncidents(){
 incidentLimit=Number(byId("incident-limit").value);
 const params=new URLSearchParams({limit:String(incidentLimit),offset:String(incidentOffset)});
 for(const [id,key] of [["incident-status","status"],["incident-severity","severity"],["incident-category","category"],["incident-source","source"]]){
  const value=byId(id).value.trim();if(value)params.set(key,value);
 }
 setText("incident-message","Loading persisted incident records…");
 byId("incident-apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/incidents?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  const body=byId("incident-rows");body.replaceChildren();
  for(const item of data.items||[]){
   const tr=document.createElement("tr");
   const idCell=document.createElement("td");
   const link=document.createElement("button");link.type="button";link.className="incident-id";link.textContent=item.incident_id;
   link.addEventListener("click",()=>loadIncidentDetail(item.incident_id));
   idCell.append(link);tr.append(idCell);
   const values=[item.status,item.severity,item.category,item.source,JSON.stringify(item.scope||{}),item.latest_event_at_utc||"—",item.event_count??0,item.latest_actor||"—"];
   for(let i=0;i<values.length;i++){
    const td=document.createElement("td");td.textContent=String(values[i]??"—");
    if(i===0)td.className=item.status==="resolved"?"good":"status";
    if(i===1)td.className=item.severity==="critical"||item.severity==="high"?"error":"status";
    tr.append(td);
   }
   body.append(tr);
  }
  if(!body.children.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=9;td.className="muted";td.textContent="No persisted incidents match these filters.";tr.append(td);body.append(tr)}
  const total=Number(data.total||0),returned=Number(data.returned||0);
  setText("incident-message",number(total)+" persisted incidents; "+number(returned)+" returned on this page.");
  const page=Math.floor(incidentOffset/incidentLimit)+1,pages=Math.max(1,Math.ceil(total/incidentLimit));
  setText("incident-page-label","Page "+page+" of "+pages+" · filtered total");
  byId("incident-prev").disabled=incidentOffset===0;
  byId("incident-next").disabled=incidentOffset+returned>=total;
 }catch(error){
  setText("incident-message","Incident event store unavailable: "+error.message);
  byId("incident-message").className="notice error";
  const body=byId("incident-rows");body.replaceChildren();
  const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=9;td.className="muted";td.textContent="No authoritative incident records are currently available.";tr.append(td);body.append(tr);
  setText("incident-page-label","Page —");byId("incident-prev").disabled=true;byId("incident-next").disabled=true;
 }finally{byId("incident-apply").disabled=false}
}
async function loadIncidentDetail(incidentId){
 const id=(incidentId||byId("incident-detail-id").value).trim();
 if(!id){setText("incident-detail","Enter an incident ID or select one from the table.");return}
 byId("incident-detail-id").value=id;
 const root=byId("incident-detail");root.replaceChildren();
 const loading=document.createElement("span");loading.className="muted";loading.textContent="Loading incident history…";root.append(loading);
 try{
  const params=new URLSearchParams({incident_id:id});
  const response=await fetch("/api/v1/admin/incidents?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  root.replaceChildren();
  const heading=document.createElement("h3");heading.textContent=data.incident_id+" · "+data.status+" · "+data.severity;root.append(heading);
  const meta=document.createElement("p");meta.className="muted";meta.textContent="Source: "+data.source+" · Category: "+data.category+" · Scope: "+JSON.stringify(data.scope||{});root.append(meta);
  for(const event of data.events||[]){
   const article=document.createElement("article");article.className="chip incident-event";
   const title=document.createElement("strong");title.textContent="#"+event.sequence+" "+event.event_type+" · "+event.occurred_at_utc;article.append(title);
   const summary=document.createElement("p");summary.textContent=event.summary;article.append(summary);
   const details=document.createElement("p");details.className="muted";details.textContent="Actor: "+event.actor+" · Severity: "+event.severity+" · Evidence: "+(event.evidence_refs||[]).join(", ");article.append(details);
   root.append(article);
  }
 }catch(error){
  root.replaceChildren();const message=document.createElement("span");message.className="error";message.textContent="Incident history unavailable: "+error.message;root.append(message);
 }
}
async function load(){
 limit=Number(byId("limit").value);
 const params=new URLSearchParams({...filters(),limit:String(limit),offset:String(offset)});
 setText("message","Loading registry page…");byId("apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/competition-coverage?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  total=data.total_competitions||0;
  setText("total",number(total));setText("returned",number(data.returned_competitions));
  setText("providers",number(Object.values(data.provider_reference_counts||{}).reduce((a,b)=>a+b,0)));
  setText("gaps",number(Object.values(data.evidence_gap_counts||{}).reduce((a,b)=>a+b,0)));
  chips("levels",data.by_coverage_level);chips("gap-list",data.evidence_gap_counts,true);
  const body=byId("rows");body.replaceChildren();
  for(const item of data.competitions||[]){
   const tr=document.createElement("tr");
   const markets=(item.market_status||[]).map(m=>m.market_id+" ("+m.status+")").join(", ")||"—";
   const values=[item.name,item.sport_id,item.country_code||"—",item.gender,item.age_group,item.scope,item.coverage_level,item.provider_reference_count,item.season_count,markets,(item.evidence_gaps||[]).length];
   for(let i=0;i<values.length;i++){const td=document.createElement("td");td.textContent=String(values[i]);if(i===6)td.className=item.coverage_level==="research_eligible"?"good":"status";tr.append(td)}
   body.append(tr);
  }
  if(!body.children.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=11;td.className="muted";td.textContent="No competitions match these filters.";tr.append(td);body.append(tr)}
  const page=Math.floor(offset/limit)+1;const pages=Math.max(1,Math.ceil(total/limit));
  setText("page-label","Page "+page+" of "+pages+" · summaries cover this page only");
  byId("prev").disabled=offset===0;byId("next").disabled=offset+Number(data.returned_competitions||0)>=total;
  setText("message","Registry data loaded. "+number(total)+" matching competitions.");
 }catch(error){setText("message","Unable to load registry: "+error.message);byId("message").className="notice error";byId("rows").replaceChildren();for(const id of ["total","returned","providers","gaps"])setText(id,"—");chips("levels",{});chips("gap-list",{})}
 finally{byId("apply").disabled=false}
}
byId("apply").addEventListener("click",()=>{offset=0;byId("message").className="notice";load()});
byId("reset").addEventListener("click",()=>{for(const id of ["sport","country","gender","age","coverage"])byId(id).value="";byId("limit").value="50";offset=0;byId("message").className="notice";load()});
byId("prev").addEventListener("click",()=>{offset=Math.max(0,offset-limit);load()});
byId("next").addEventListener("click",()=>{offset+=limit;load()});
byId("ingestion-apply").addEventListener("click",()=>{ingestionOffset=0;byId("ingestion-message").className="notice";loadIngestion()});
byId("ingestion-prev").addEventListener("click",()=>{ingestionOffset=Math.max(0,ingestionOffset-ingestionLimit);loadIngestion()});
byId("ingestion-next").addEventListener("click",()=>{ingestionOffset+=ingestionLimit;loadIngestion()});
byId("ingestion-limit").addEventListener("change",()=>{ingestionOffset=0;loadIngestion()});
byId("incident-apply").addEventListener("click",()=>{incidentOffset=0;byId("incident-message").className="notice";loadIncidents()});
byId("incident-prev").addEventListener("click",()=>{incidentOffset=Math.max(0,incidentOffset-incidentLimit);loadIncidents()});
byId("incident-next").addEventListener("click",()=>{incidentOffset+=incidentLimit;loadIncidents()});
byId("incident-limit").addEventListener("change",()=>{incidentOffset=0;loadIncidents()});
byId("incident-detail-load").addEventListener("click",()=>loadIncidentDetail());
byId("poll-apply").addEventListener("click",()=>{pollOffset=0;byId("poll-message").className="notice";loadPolls()});
byId("poll-prev").addEventListener("click",()=>{pollOffset=Math.max(0,pollOffset-pollLimit);loadPolls()});
byId("poll-next").addEventListener("click",()=>{pollOffset+=pollLimit;loadPolls()});
loadPolls();
loadIngestion();
loadIncidents();
loadHealth();
load();
</script>
</body></html>""".replace("__NONCE__", nonce)
