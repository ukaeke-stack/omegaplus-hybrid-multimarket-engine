/* APP-20: safe rendering for validated forecast-job observations. No provider/network integration. */
(function(root,factory){
 const api=factory(root);
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaForecastResultView=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(root){
 "use strict";
 const escapeHTML=value=>String(value??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
 const isRecord=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
 const percent=value=>(value*100).toFixed(1)+"%";
 const label=value=>String(value||"").replaceAll("_"," ");
 function shell(title,body,kind){return '<section class="forecast-observation forecast-'+escapeHTML(kind)+'" data-forecast-state="'+escapeHTML(kind)+'"><header class="forecast-observation-header"><span class="eyebrow">FORECAST RESPONSE</span><h3>'+escapeHTML(title)+'</h3></header>'+body+'</section>';}
 function renderCompleted(job,contract){
  const result=job.result,model=result.model,cal=model.calibration,prov=result.provenance;
  const metadata='<div class="forecast-meta"><span><small>Result ID</small><b>'+escapeHTML(result.result_id)+'</b></span><span><small>Model</small><b>'+escapeHTML(model.name)+' · '+escapeHTML(model.version)+'</b></span><span><small>Calibration status</small><b>'+escapeHTML(label(cal.status))+'</b></span><span><small>Generated</small><b>'+escapeHTML(result.generated_at)+'</b></span></div>';
  const cards=result.forecasts.map(f=>{
   const markets=f.markets.map(m=>{
    const selected=m.selected_outcome_key;
    const outcomes=m.outcomes.map(o=>'<li class="forecast-outcome '+(o.key===selected?'is-selected':'')+'"><span>'+escapeHTML(label(o.key))+(o.key===selected?' <b class="forecast-selected-label">Selected</b>':'')+'</span><strong>'+percent(o.probability)+'</strong></li>').join("");
    const confidence=m.confidence?'<div class="forecast-metric"><small>Confidence indicator <span>· '+escapeHTML(label(m.confidence.basis))+'</span></small><b>'+percent(m.confidence.score)+'</b><p>Separate from outcome probability; interpretation depends on its stated basis.</p></div>':'<div class="forecast-metric"><small>Confidence indicator</small><b>Not supplied</b><p>No confidence value was provided.</p></div>';
    const interval=m.uncertainty.interval?'<p class="forecast-interval">Uncertainty range: '+percent(m.uncertainty.interval.lower)+' – '+percent(m.uncertainty.interval.upper)+'</p>':"";
    return '<section class="forecast-market-card"><h5>'+escapeHTML(label(m.market_key))+'</h5><div class="forecast-columns"><div class="forecast-metric"><small>Outcome probability distribution</small><ul class="forecast-outcomes">'+outcomes+'</ul></div>'+confidence+'</div><div class="forecast-uncertainty"><b>Uncertainty: '+escapeHTML(label(m.uncertainty.level))+'</b><p>'+escapeHTML(m.uncertainty.explanation)+'</p>'+interval+'</div></section>';
   }).join("");
   return '<article class="forecast-fixture-card"><h4>Fixture '+escapeHTML(f.fixture_id)+'</h4>'+markets+'</article>';
  }).join("");
  const sources=prov.sources.length?prov.sources.map(s=>'<li><b>'+escapeHTML(s.source_id)+'</b> · '+escapeHTML(label(s.source_type))+(s.retrieved_at?' · retrieved '+escapeHTML(s.retrieved_at):'')+'</li>').join(""):'<li>No source records supplied.</li>';
  const provenance='<section class="forecast-provenance"><h4>Source provenance</h4><p>Data as of: <b>'+escapeHTML(prov.data_as_of)+'</b></p><ul>'+sources+'</ul></section>';
  const warnings=Array.isArray(result.warnings)&&result.warnings.length?'<section class="forecast-warnings"><h4>Warnings</h4><ul>'+result.warnings.map(w=>'<li>'+escapeHTML(w)+'</li>').join("")+'</ul></section>':"";
  const calibration=cal.status==="calibrated"?'Calibration evidence: '+escapeHTML(cal.method)+' · '+escapeHTML(cal.reference_dataset)+' · '+escapeHTML(cal.calibrated_at):'Calibration is '+escapeHTML(label(cal.status))+'; do not interpret this result as proven calibrated.';
  return {ok:true,kind:"completed",html:shell("Forecast results",metadata+'<p class="forecast-calibration-note">'+calibration+'</p>'+cards+provenance+warnings,"completed")};
 }
 function renderObservation(job){
  const jobContract=root&&root.ResearchJobResponse;
  const resultContract=root&&root.ForecastResultContract;
  if(!jobContract||!resultContract)return {ok:false,kind:"invalid",code:"validators_unavailable",html:shell("Result unavailable","<p>Required response validators are unavailable. No result was displayed.</p>","invalid")};
  const jobCheck=jobContract.validateResponse(job);
  if(!jobCheck.valid)return {ok:false,kind:"invalid",code:"invalid_job_response",html:shell("Invalid forecast response","<p>The response failed its contract checks. No forecast values were displayed.</p>","invalid")};
  if(job.status==="accepted"||job.status==="queued"||job.status==="processing"){
   const titles={accepted:"Request accepted",queued:"Forecast queued",processing:"Forecast processing"};
   return {ok:true,kind:job.status,html:shell(titles[job.status],'<p>Forecast is not ready. No prediction values are available yet.</p><p>Job ID: <b>'+escapeHTML(job.job_id)+'</b></p><p>Last updated: '+escapeHTML(job.updated_at)+'</p>',job.status)};
  }
  if(job.status==="failed"){
   const code=job.error.code;
   return {ok:true,kind:"failed",html:shell("Forecast failed",'<p>The forecast service did not produce a result.</p><p>Reason code: <b>'+escapeHTML(code)+'</b></p><p>Retryable: <b>'+(job.error.retryable===true?"Yes":job.error.retryable===false?"No":"Not specified")+'</b></p><p>No probability or selection is available.</p>',"failed")};
  }
  if(job.status==="abstained"){
   const abstention=job.abstention;
   return {ok:true,kind:"abstained",html:shell("No prediction issued",'<p>The forecast abstained rather than issuing an unsupported selection.</p><p>Reason code: <b>'+escapeHTML(abstention.reason_code)+'</b></p>'+(abstention.explanation?'<p>'+escapeHTML(abstention.explanation)+'</p>':"")+'<p>No probability or confidence score is available.</p>',"abstained")};
  }
  const resultCheck=resultContract.validateForecastResult(job.result);
  if(!resultCheck.valid)return {ok:false,kind:"invalid",code:"invalid_forecast_result",html:shell("Forecast result rejected","<p>The completed job contained a result that failed forecast-result validation. No prediction cards were displayed.</p>","invalid")};
  return renderCompleted(job,resultContract);
 }
 function mount(target,job){
  if(!target||typeof target!=="object"||!("innerHTML" in target))return {ok:false,kind:"invalid",code:"render_target_missing"};
  const output=renderObservation(job);
  target.innerHTML=output.html;
  target.dataset.forecastState=output.kind;
  return {ok:output.ok,kind:output.kind,code:output.code||null};
 }
 return Object.freeze({renderObservation,mount,escapeHTML});
});
