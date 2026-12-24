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
.poll-toolbar{display:grid;grid-template-columns:1.3fr 1.3fr 1.3fr 1fr 1fr auto;gap:10px;align-items:end;margin-bottom:12px}.poll-summary{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.poll-error{color:#ffaaa5}.policy-toolbar{display:grid;grid-template-columns:2fr 2fr 1fr auto;gap:10px;align-items:end;margin-bottom:12px}.policy-summary{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.access-toolbar{display:grid;grid-template-columns:1.4fr 1.4fr 1.2fr 1.2fr 1fr auto;gap:10px;align-items:end;margin-bottom:12px}.access-summary{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.polling-state-toolbar{display:grid;grid-template-columns:2fr 1fr auto;gap:10px;align-items:end;margin-bottom:12px}.polling-state-summary{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}.heartbeat-toolbar{display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:10px;align-items:end;margin-bottom:12px}.heartbeat-summary{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}@media(max-width:900px){.heartbeat-toolbar{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:600px){.heartbeat-toolbar{grid-template-columns:1fr 1fr}}@media(max-width:900px){.polling-state-toolbar{grid-template-columns:2fr 1fr}}@media(max-width:600px){.polling-state-toolbar{grid-template-columns:1fr 1fr}}@media(max-width:900px){.access-toolbar{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:600px){.access-toolbar{grid-template-columns:1fr 1fr}}@media(max-width:900px){.policy-toolbar{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:600px){.policy-toolbar{grid-template-columns:1fr 1fr}}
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
<section class="panel" aria-label="Source freshness policies">
<h2>Source-specific freshness policies</h2>
<div class="policy-toolbar">
<label>Source<input id="policy-source" placeholder="Exact telemetry source"></label>
<label>Operation<input id="policy-operation" placeholder="Exact operation"></label>
<label>Rows<select id="policy-limit"><option>10</option><option selected>25</option><option>50</option><option>100</option><option>250</option><option>500</option></select></label>
<div><button id="policy-apply">Refresh policies</button></div>
</div>
<div id="policy-summary" class="policy-summary"><span class="chip">Waiting for policy registry…</span></div>
<p id="policy-message" class="notice" role="status" aria-live="polite">Checking persisted freshness policy definitions…</p>
<div class="table-wrap"><table><thead><tr><th>Policy ID</th><th>Version</th><th>Source</th><th>Operation</th><th>Exact scope</th><th>Threshold (s)</th><th>Valid from (UTC)</th><th>Valid until (UTC)</th><th>Declared status</th><th>Evidence reference</th><th>Approved by</th><th>Approval reference</th></tr></thead><tbody id="policy-rows"><tr><td colspan="12" class="muted">Waiting for freshness policy store…</td></tr></tbody></table></div>
<div class="pagination"><span id="policy-page-label" class="muted">Page —</span><div><button class="secondary" id="policy-prev">Previous</button> <button id="policy-next">Next</button></div></div>
<p class="notice">Policies are configuration records, not live provider telemetry or measured health. An “approved” value is caller-supplied metadata, not independently authenticated or verified by this registry. Provisional thresholds are not approved SLOs. No matching policy means no fallback threshold. This read-only panel does not approve policies or authorize training, serving or publication.</p>
</section>
<section class="panel" aria-label="Provider account access evidence">
<h2>Provider account access evidence</h2>
<div class="access-toolbar">
<label>Provider ID<input id="access-provider" placeholder="Provider identifier"></label>
<label>Account scope reference<input id="access-account" placeholder="Opaque account-scope reference"></label>
<label>Capability<input id="access-capability" placeholder="e.g. fixtures"></label>
<label>Access status<select id="access-status"><option value="">All statuses</option><option>connected</option><option>unauthorized</option><option>rate_limited</option><option>unavailable</option><option>not_configured</option><option>unknown</option><option>disabled</option></select></label>
<label>Rows<select id="access-limit"><option>10</option><option selected>25</option><option>50</option><option>100</option><option>250</option><option>500</option></select></label>
<div><button id="access-apply">Refresh evidence</button></div>
</div>
<div id="access-summary" class="access-summary"><span class="chip">Waiting for provider access evidence…</span></div>
<p id="access-message" class="notice" role="status" aria-live="polite">Checking persisted provider access observations…</p>
<div class="table-wrap"><table><thead><tr><th>Evidence ID</th><th>Provider</th><th>Account scope</th><th>Capability</th><th>Reported access status</th><th>Observed (UTC)</th><th>Source</th><th>Evidence reference</th><th>Valid until (UTC)</th><th>Quota limit</th><th>Quota period</th></tr></thead><tbody id="access-rows"><tr><td colspan="11" class="muted">Waiting for provider access evidence store…</td></tr></tbody></table></div>
<div class="pagination"><span id="access-page-label" class="muted">Page —</span><div><button class="secondary" id="access-prev">Previous</button> <button id="access-next">Next</button></div></div>
<p class="notice">These are caller-supplied, account-scoped observations, not live checks performed by this console. “Connected” is only a status reported at the recorded time. Quotas are reported values. API access does not establish data licensing, redistribution rights, fixture completeness or prediction readiness. Do not store credentials or raw account secrets in scope references or evidence fields.</p>
</section>
<section class="panel" aria-label="Provider polling lease and scheduler state">
<h2>Provider polling leases and scheduler state</h2>
<div class="polling-state-toolbar">
<label>Provider ID<input id="polling-state-provider" placeholder="Optional exact provider ID"></label>
<label>Rows<select id="polling-state-limit"><option>10</option><option selected>25</option><option>50</option><option>100</option><option>200</option></select></label>
<div><button id="polling-state-apply">Refresh scheduler state</button></div>
</div>
<div id="polling-state-summary" class="polling-state-summary"><span class="chip">Waiting for scheduler database…</span></div>
<p id="polling-state-message" class="notice" role="status" aria-live="polite">Checking persisted provider polling leases…</p>
<div class="table-wrap"><table><thead><tr><th>Provider</th><th>Lease state</th><th>Schedule state</th><th>Interval (s)</th><th>Next poll (UTC)</th><th>Lease until (UTC)</th><th>Failures</th><th>Last attempt (UTC)</th><th>Attempt age (s)</th><th>Last success (UTC)</th><th>Success age (s)</th><th>Last error</th><th>Quarantine reason</th><th>Events</th><th>Latest event</th></tr></thead><tbody id="polling-state-rows"><tr><td colspan="15" class="muted">Waiting for scheduler database…</td></tr></tbody></table></div>
<div class="pagination"><span id="polling-state-page-label" class="muted">Page —</span><div><button class="secondary" id="polling-state-prev">Previous</button> <button id="polling-state-next">Next</button></div></div>
<p class="notice">This is scheduler lease state, not worker-process liveness or provider health. Active leases do not prove work is progressing; expired leases do not prove a worker process is dead. This view never exposes lease tokens and does not renew leases or alter schedules.</p>
</section>
<section class="panel" aria-label="Worker process heartbeats">
<h2>Worker process heartbeats</h2>
<div class="heartbeat-toolbar">
<label>Worker name<input id="heartbeat-worker" placeholder="Optional exact worker name"></label>
<label>Rows<select id="heartbeat-limit"><option>10</option><option selected>25</option><option>50</option><option>100</option><option>200</option></select></label>
<label>Stale threshold (s)<input id="heartbeat-threshold" type="number" min="1" max="86400" value="90"></label>
<div><button id="heartbeat-apply">Refresh heartbeats</button></div>
</div>
<div id="heartbeat-summary" class="heartbeat-summary"><span class="chip">Waiting for worker heartbeat ledger…</span></div>
<p id="heartbeat-message" class="notice" role="status" aria-live="polite">Checking persisted worker process heartbeats…</p>
<div class="table-wrap"><table><thead><tr><th>Worker</th><th>Instance ID</th><th>Lifecycle status</th><th>Freshness</th><th>Heartbeat age (s)</th><th>Last heartbeat (UTC)</th><th>Started (UTC)</th><th>Interval (s)</th><th>Events</th><th>Configuration</th><th>Timestamp order anomaly</th></tr></thead><tbody id="heartbeat-rows"><tr><td colspan="11" class="muted">Waiting for worker heartbeat store…</td></tr></tbody></table></div>
<div class="pagination"><span id="heartbeat-page-label" class="muted">Page —</span><div><button class="secondary" id="heartbeat-prev">Previous</button> <button id="heartbeat-next">Next</button></div></div>
<p class="notice">This is a process-level heartbeat emitted by the data-acquisition supervisor. Fresh means a recent heartbeat was persisted; it does not prove the supervisor main loop is progressing, child task completion, provider connectivity, data completeness or prediction readiness. Stale means no recent heartbeat was observed, not definitive proof that the process is dead.</p>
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
let policyOffset=0,policyLimit=25;
async function loadPolicies(){
 policyLimit=Number(byId("policy-limit").value);
 const params=new URLSearchParams({limit:String(policyLimit),offset:String(policyOffset)});
 const source=byId("policy-source").value.trim();
 const operation=byId("policy-operation").value.trim();
 if(source)params.set("source",source);
 if(operation)params.set("operation",operation);
 setText("policy-message","Loading persisted freshness policies…");
 byId("policy-apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/freshness-policies?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  const items=data.items||[];
  const summary=byId("policy-summary");summary.replaceChildren();
  for(const [name,value] of [["Matching policies",data.total],["Returned",items.length],["Provisional",items.filter(x=>x.policy_status==="provisional").length],["Declared approved",items.filter(x=>x.policy_status==="approved").length]]){
   const chip=document.createElement("span");chip.className="chip";chip.textContent=name+": "+number(value);summary.append(chip);
  }
  const body=byId("policy-rows");body.replaceChildren();
  for(const item of items){
   const tr=document.createElement("tr");
   const values=[item.policy_id,item.version,item.source,item.operation,JSON.stringify(item.scope),item.freshness_seconds,item.valid_from_utc,item.valid_until_utc||"Open-ended",(item.policy_status==="approved"?"approved · asserted":"provisional"),item.evidence_ref,item.approved_by||"—",item.approval_ref||"—"];
   for(let i=0;i<values.length;i++){
    const td=document.createElement("td");td.textContent=String(values[i]??"—");
    if(i===0)td.className="run-id";
    if(i===8)td.className=item.policy_status==="approved"?"good":"status";
    tr.append(td);
   }
   body.append(tr);
  }
  if(!items.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=12;td.className="muted";td.textContent="No persisted freshness policies match these filters.";tr.append(td);body.append(tr)}
  const total=Number(data.total||0),page=Math.floor(policyOffset/policyLimit)+1,pages=Math.max(1,Math.ceil(total/policyLimit));
  setText("policy-message",number(total)+" persisted policy versions; "+number(items.length)+" returned.");
  setText("policy-page-label","Page "+page+" of "+pages+" · full filtered total");
  byId("policy-prev").disabled=policyOffset===0;
  byId("policy-next").disabled=policyOffset+items.length>=total;
 }catch(error){
  setText("policy-message","Freshness policy store unavailable: "+error.message);
  byId("policy-message").className="notice error";
  const body=byId("policy-rows");body.replaceChildren();
  const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=12;td.className="muted";td.textContent="No authoritative policy definitions are currently available.";tr.append(td);body.append(tr);
  setText("policy-page-label","Page —");byId("policy-prev").disabled=true;byId("policy-next").disabled=true;
 }finally{byId("policy-apply").disabled=false}
}
let accessOffset=0,accessLimit=25;
async function loadProviderAccess(){
 accessLimit=Number(byId("access-limit").value);
 const params=new URLSearchParams({limit:String(accessLimit),offset:String(accessOffset)});
 const provider=byId("access-provider").value.trim();
 const account=byId("access-account").value.trim();
 const capability=byId("access-capability").value.trim();
 const status=byId("access-status").value;
 if(provider)params.set("provider_id",provider);
 if(account)params.set("account_scope_ref",account);
 if(capability)params.set("capability",capability);
 if(status)params.set("access_status",status);
 setText("access-message","Loading persisted provider access evidence…");
 byId("access-apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/provider-access-evidence?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  const items=data.items||[];
  const summary=byId("access-summary");summary.replaceChildren();
  const counts={};for(const item of items)counts[item.access_status]=(counts[item.access_status]||0)+1;
  for(const [name,value] of [["Matching records",data.total],["Returned",data.returned],...Object.entries(counts)]){
   const chip=document.createElement("span");chip.className="chip";chip.textContent=name.replaceAll("_"," ")+": "+number(value);summary.append(chip);
  }
  const body=byId("access-rows");body.replaceChildren();
  for(const item of items){
   const tr=document.createElement("tr");
   const values=[item.evidence_id,item.provider_id,item.account_scope_ref,item.capability,item.access_status,item.observed_at_utc,item.source,item.evidence_ref,item.valid_until_utc||"—",item.quota_limit??"—",item.quota_period||"—"];
   for(let i=0;i<values.length;i++){
    const td=document.createElement("td");td.textContent=String(values[i]??"—");
    if(i===0)td.className="run-id";
    if(i===4)td.className=item.access_status==="connected"?"good":item.access_status==="unauthorized"||item.access_status==="unavailable"?"error":"status";
    tr.append(td);
   }
   body.append(tr);
  }
  if(!items.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=11;td.className="muted";td.textContent="No provider access evidence matches these filters.";tr.append(td);body.append(tr)}
  const total=Number(data.total||0),page=Math.floor(accessOffset/accessLimit)+1,pages=Math.max(1,Math.ceil(total/accessLimit));
  setText("access-message",number(total)+" persisted observations; "+number(items.length)+" returned.");
  setText("access-page-label","Page "+page+" of "+pages+" · full filtered total");
  byId("access-prev").disabled=accessOffset===0;
  byId("access-next").disabled=accessOffset+items.length>=total;
 }catch(error){
  setText("access-message","Provider access evidence unavailable: "+error.message);
  byId("access-message").className="notice error";
  const body=byId("access-rows");body.replaceChildren();
  const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=11;td.className="muted";td.textContent="No authoritative provider access evidence is currently available.";tr.append(td);body.append(tr);
  setText("access-page-label","Page —");byId("access-prev").disabled=true;byId("access-next").disabled=true;
 }finally{byId("access-apply").disabled=false}
}
let pollingStateOffset=0,pollingStateLimit=25;
async function loadProviderPollingState(){
 pollingStateLimit=Number(byId("polling-state-limit").value);
 const params=new URLSearchParams({limit:String(pollingStateLimit),offset:String(pollingStateOffset)});
 const provider=byId("polling-state-provider").value.trim();
 if(provider)params.set("provider_id",provider);
 setText("polling-state-message","Loading persisted provider polling state…");
 byId("polling-state-apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/provider-polling-state?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  const items=data.items||[];
  const summary=byId("polling-state-summary");summary.replaceChildren();
  for(const [name,value] of [["Matching providers",data.total],["Returned",data.returned],...Object.entries(data.lease_state_counts_this_page||{}).map(([k,v])=>["Lease · "+k,v]),...Object.entries(data.schedule_state_counts_this_page||{}).map(([k,v])=>["Schedule · "+k,v])]){
   const chip=document.createElement("span");chip.className="chip";chip.textContent=name+": "+number(value);summary.append(chip);
  }
  const body=byId("polling-state-rows");body.replaceChildren();
  for(const item of items){
   const tr=document.createElement("tr");
   const values=[item.provider_id,item.lease_state,item.schedule_state,item.interval_seconds,item.next_poll_at_utc||"—",item.lease_until_utc||"—",item.consecutive_failures,item.last_attempt_at_utc||"—",item.last_attempt_age_seconds??"—",item.last_success_at_utc||"—",item.last_success_age_seconds??"—",item.last_error_code||"—",item.quarantine_reason_code||"—",item.event_count,item.last_event_type||"—"];
   for(let i=0;i<values.length;i++){
    const td=document.createElement("td");td.textContent=String(values[i]??"—");
    if(i===0)td.className="run-id";
    if(i===1)td.className=item.lease_state==="lease_active"?"good":item.lease_state==="quarantined"||item.lease_state==="lease_expired"?"status":"terminal";
    if(i===2)td.className=item.schedule_state==="in_progress"?"good":item.schedule_state==="blocked"?"error":"status";
    tr.append(td);
   }
   body.append(tr);
  }
  if(!items.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=15;td.className="muted";td.textContent="No provider polling state records match these filters.";tr.append(td);body.append(tr)}
  const total=Number(data.total||0),page=Math.floor(pollingStateOffset/pollingStateLimit)+1,pages=Math.max(1,Math.ceil(total/pollingStateLimit));
  setText("polling-state-message",number(total)+" scheduler records; "+number(items.length)+" returned. Evaluated at "+data.as_of_utc+".");
  setText("polling-state-page-label","Page "+page+" of "+pages+" · full filtered total");
  byId("polling-state-prev").disabled=pollingStateOffset===0;
  byId("polling-state-next").disabled=pollingStateOffset+items.length>=total;
 }catch(error){
  setText("polling-state-message","Provider polling state unavailable: "+error.message);
  byId("polling-state-message").className="notice error";
  const body=byId("polling-state-rows");body.replaceChildren();
  const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=15;td.className="muted";td.textContent="No authoritative provider polling state is currently available.";tr.append(td);body.append(tr);
  setText("polling-state-page-label","Page —");byId("polling-state-prev").disabled=true;byId("polling-state-next").disabled=true;
 }finally{byId("polling-state-apply").disabled=false}
}
let heartbeatOffset=0,heartbeatLimit=25;
async function loadWorkerHeartbeats(){
 heartbeatLimit=Number(byId("heartbeat-limit").value);
 const threshold=Number(byId("heartbeat-threshold").value);
 const params=new URLSearchParams({limit:String(heartbeatLimit),offset:String(heartbeatOffset),freshness_threshold_seconds:String(threshold)});
 const worker=byId("heartbeat-worker").value.trim();
 if(worker)params.set("worker_name",worker);
 setText("heartbeat-message","Loading persisted worker process heartbeats…");
 byId("heartbeat-apply").disabled=true;
 try{
  const response=await fetch("/api/v1/admin/worker-heartbeats?"+params.toString(),{method:"GET",credentials:"same-origin",headers:{Accept:"application/json"},cache:"no-store"});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||("HTTP "+response.status));
  const items=data.items||[];
  const summary=byId("heartbeat-summary");summary.replaceChildren();
  for(const [name,value] of [["Worker instances",data.total],["Returned",data.returned],...Object.entries(data.freshness_counts_this_page||{})]){
   const chip=document.createElement("span");chip.className="chip";chip.textContent=name+": "+number(value);summary.append(chip);
  }
  const body=byId("heartbeat-rows");body.replaceChildren();
  for(const item of items){
   const tr=document.createElement("tr");
   const values=[item.worker_name,item.instance_id,item.status,item.freshness_state,item.heartbeat_age_seconds,item.heartbeat_at_utc,item.started_at_utc,item.heartbeat_interval_seconds,item.event_count,JSON.stringify(item.configuration),item.timestamp_order_anomaly?"Yes":"No"];
   for(let i=0;i<values.length;i++){
    const td=document.createElement("td");td.textContent=String(values[i]??"—");
    if(i===0||i===1)td.className="run-id";
    if(i===2)td.className=item.status==="running"?"good":"terminal";
    if(i===3)td.className=item.freshness_state==="fresh"?"good":item.freshness_state==="stale"||item.freshness_state==="clock_skew"?"status":"terminal";
    tr.append(td);
   }
   body.append(tr);
  }
  if(!items.length){const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=11;td.className="muted";td.textContent="No worker heartbeat instances are recorded.";tr.append(td);body.append(tr)}
  const total=Number(data.total||0),page=Math.floor(heartbeatOffset/heartbeatLimit)+1,pages=Math.max(1,Math.ceil(total/heartbeatLimit));
  setText("heartbeat-message",number(total)+" worker instances; "+number(items.length)+" returned. Evaluated at "+data.as_of_utc+".");
  setText("heartbeat-page-label","Page "+page+" of "+pages+" · full filtered total");
  byId("heartbeat-prev").disabled=heartbeatOffset===0;
  byId("heartbeat-next").disabled=heartbeatOffset+items.length>=total;
 }catch(error){
  setText("heartbeat-message","Worker heartbeat store unavailable: "+error.message);
  byId("heartbeat-message").className="notice error";
  const body=byId("heartbeat-rows");body.replaceChildren();
  const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=11;td.className="muted";td.textContent="No authoritative worker heartbeat records are currently available.";tr.append(td);body.append(tr);
  setText("heartbeat-page-label","Page —");byId("heartbeat-prev").disabled=true;byId("heartbeat-next").disabled=true;
 }finally{byId("heartbeat-apply").disabled=false}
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
byId("heartbeat-apply").addEventListener("click",()=>{heartbeatOffset=0;byId("heartbeat-message").className="notice";loadWorkerHeartbeats()});
byId("heartbeat-prev").addEventListener("click",()=>{heartbeatOffset=Math.max(0,heartbeatOffset-heartbeatLimit);loadWorkerHeartbeats()});
byId("heartbeat-next").addEventListener("click",()=>{heartbeatOffset+=heartbeatLimit;loadWorkerHeartbeats()});
byId("heartbeat-limit").addEventListener("change",()=>{heartbeatOffset=0;loadWorkerHeartbeats()});
byId("heartbeat-threshold").addEventListener("change",()=>{heartbeatOffset=0;loadWorkerHeartbeats()});
byId("polling-state-apply").addEventListener("click",()=>{pollingStateOffset=0;byId("polling-state-message").className="notice";loadProviderPollingState()});
byId("polling-state-prev").addEventListener("click",()=>{pollingStateOffset=Math.max(0,pollingStateOffset-pollingStateLimit);loadProviderPollingState()});
byId("polling-state-next").addEventListener("click",()=>{pollingStateOffset+=pollingStateLimit;loadProviderPollingState()});
byId("polling-state-limit").addEventListener("change",()=>{pollingStateOffset=0;loadProviderPollingState()});
byId("access-apply").addEventListener("click",()=>{accessOffset=0;byId("access-message").className="notice";loadProviderAccess()});
byId("access-prev").addEventListener("click",()=>{accessOffset=Math.max(0,accessOffset-accessLimit);loadProviderAccess()});
byId("access-next").addEventListener("click",()=>{accessOffset+=accessLimit;loadProviderAccess()});
byId("access-limit").addEventListener("change",()=>{accessOffset=0;loadProviderAccess()});
byId("policy-apply").addEventListener("click",()=>{policyOffset=0;byId("policy-message").className="notice";loadPolicies()});
byId("policy-prev").addEventListener("click",()=>{policyOffset=Math.max(0,policyOffset-policyLimit);loadPolicies()});
byId("policy-next").addEventListener("click",()=>{policyOffset+=policyLimit;loadPolicies()});
byId("policy-limit").addEventListener("change",()=>{policyOffset=0;loadPolicies()});
byId("poll-apply").addEventListener("click",()=>{pollOffset=0;byId("poll-message").className="notice";loadPolls()});
byId("poll-prev").addEventListener("click",()=>{pollOffset=Math.max(0,pollOffset-pollLimit);loadPolls()});
byId("poll-next").addEventListener("click",()=>{pollOffset+=pollLimit;loadPolls()});
loadWorkerHeartbeats();
loadProviderPollingState();
loadProviderAccess();
loadPolicies();
loadPolls();
loadIngestion();
loadHealth();
load();
</script>
</body></html>""".replace("__NONCE__", nonce)
