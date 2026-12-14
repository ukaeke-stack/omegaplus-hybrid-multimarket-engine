/* APP-24: read-only reporting over verified evaluation ledger records. */
(function(root,factory){const api=factory();if(typeof module==="object"&&module.exports)module.exports=api;if(root)root.OmegaForecastEvaluationView=api;})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
 const pct=v=>Number.isFinite(v)?(v*100).toFixed(1)+"%":"—";
 const metric=v=>Number.isFinite(v)?v.toFixed(4):"—";
 function render(repository,filters){
  const f=filters||{},query=String(f.query||"").trim().toLowerCase(),market=String(f.market||""),model=String(f.model||"");
  if(!repository||typeof repository.list!=="function")return{status:"unavailable",count:0,html:'<div class="evaluation-state"><b>Evaluation history unavailable</b><p>The local evaluation repository could not be opened. No metrics are displayed.</p></div>'};
  let rows;
  try{rows=repository.list({market_key:market||undefined});if(!Array.isArray(rows))throw new Error("invalid_rows");}
  catch(_){return{status:"corrupt",count:0,html:'<div class="evaluation-state evaluation-state-warning"><b>Evaluation history could not be read</b><p>Stored records failed validation. The dashboard will not silently reset or replace them.</p></div>'};}
  const models=[...new Set(rows.map(r=>r.forecast.model.name+" · "+r.forecast.model.version))].sort();
  const filtered=rows.filter(r=>(!model||(r.forecast.model.name+" · "+r.forecast.model.version)===model)&&(!query||[r.fixture_id,r.result_id,r.request_id,r.market_key,r.forecast.model.name,r.forecast.model.version].join(" ").toLowerCase().includes(query)));
  const summary=windowlessSummarize(filtered);
  const options=values=>values.map(v=>'<option value="'+esc(v)+'"'+(v===(v===market?market:model)?'':'')+'>'+esc(v)+'</option>').join("");
  const marketOptions=[...new Set(rows.map(r=>r.market_key))].sort().map(v=>'<option value="'+esc(v)+'"'+(v===market?' selected':'')+'>'+esc(v)+'</option>').join("");
  const modelOptions=models.map(v=>'<option value="'+esc(v)+'"'+(v===model?' selected':'')+'>'+esc(v)+'</option>').join("");
  const metrics=filtered.length?'<div class="evaluation-metrics"><article><small>Verified evaluations</small><b>'+summary.count+'</b><span>records in current filter</span></article><article><small>Most-likely accuracy</small><b>'+pct(summary.accuracy)+'</b><span>Observed outcomes only</span></article><article><small>Mean Brier score</small><b>'+metric(summary.mean_brier_score)+'</b><span>Lower is better</span></article><article><small>Mean log loss</small><b>'+metric(summary.mean_log_loss)+'</b><span>Lower is better</span></article></div>':'<div class="evaluation-state"><b>No verified evaluations match this view</b><p>Metrics remain unavailable until final outcomes are explicitly verified and evaluated. Empty history is not 0% accuracy.</p></div>';
  const cards=filtered.length?'<div class="evaluation-records">'+filtered.slice().sort((a,b)=>b.evaluated_at.localeCompare(a.evaluated_at)).map(r=>'<article class="evaluation-record"><div><b>'+esc(r.fixture_id)+' · '+esc(r.market_key)+'</b><small>'+esc(r.forecast.model.name)+' '+esc(r.forecast.model.version)+' · '+esc(r.evaluated_at)+'</small></div><div class="evaluation-record-result"><b>'+ (r.metrics.most_likely_correct?'Correct':'Incorrect')+'</b><small>Actual: '+esc(r.actual.outcome_key)+' · Brier '+metric(r.metrics.brier_score)+' · Log loss '+metric(r.metrics.log_loss)+'</small></div></article>').join("")+'</div>':'';
  return{status:"ready",count:filtered.length,models,markets:[...new Set(rows.map(r=>r.market_key))].sort(),summary,html:'<div class="evaluation-toolbar"><label>Search records<input id="evaluation-search" type="search" value="'+esc(f.query||"")+'" placeholder="Fixture, result, request or model"></label><label>Market<select id="evaluation-market"><option value="">All markets</option>'+marketOptions+'</select></label><label>Model / version<select id="evaluation-model"><option value="">All models</option>'+modelOptions+'</select></label></div>'+metrics+'<div class="evaluation-scope">Scope: '+summary.count+' validated evaluation record(s). Only stored final-outcome evidence is included; this is not a live forecast, profitability or calibration report.</div>'+cards};
 }
 function windowlessSummarize(rows){if(!rows.length)return{count:0,accuracy:null,mean_brier_score:null,mean_log_loss:null};return{count:rows.length,accuracy:rows.filter(r=>r.metrics.most_likely_correct).length/rows.length,mean_brier_score:rows.reduce((s,r)=>s+r.metrics.brier_score,0)/rows.length,mean_log_loss:rows.reduce((s,r)=>s+r.metrics.log_loss,0)/rows.length};}
 return Object.freeze({render,summarize:windowlessSummarize});
});
