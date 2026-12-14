/* APP-23: guarded historical performance summaries over supplied settlement evidence. */
(function(root,factory){
 const api=factory(root);
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaForecastPerformanceReport=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(root){
 "use strict";
 const isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const round=v=>Number(v.toFixed(8));
 function buildReport(records,options){
  if(!Array.isArray(records))return {ok:false,code:"records_array_required"};
  options=isRecord(options)?options:{};
  const minSampleSize=Number.isInteger(options.minSampleSize)&&options.minSampleSize>=1&&options.minSampleSize<=10000?options.minSampleSize:30;
  const seen=new Set(),groups=new Map();
  let excluded=0,duplicates=0;
  for(const item of records){
   if(!isRecord(item)||!isRecord(item.snapshot)||!isRecord(item.settlement)){excluded++;continue;}
   const settlement=item.settlement;
   if(typeof settlement.settlement_id!=="string"||!settlement.settlement_id.trim()){excluded++;continue;}
   if(seen.has(settlement.settlement_id)){duplicates++;excluded++;continue;}
   seen.add(settlement.settlement_id);
   const result=item.snapshot.result;
   const evaluation=root&&root.OmegaForecastEvaluation;
   if(!evaluation){return {ok:false,code:"evaluation_contract_unavailable"};}
   const reconciled=evaluation.reconcile(item.snapshot,settlement);
   if(!reconciled.ok||!reconciled.eligible){excluded++;continue;}
   const model=isRecord(result.model)?result.model:{};
   const modelKey=(model.name||"unknown")+"@"+(model.version||"unknown");
   const key=modelKey+"|"+settlement.market_key;
   if(!groups.has(key))groups.set(key,{model:{name:model.name||"unknown",version:model.version||"unknown"},market_key:settlement.market_key,items:[]});
   groups.get(key).items.push({reconciled,generated_at:result.generated_at||null});
  }
  const reports=[...groups.values()].map(group=>{
   const rows=group.items,events=rows.map(x=>x.reconciled),scores=events.map(x=>x.metrics.brier_score_mean_squared_error);
   const zeroLoss=events.filter(x=>x.metrics.log_loss_status==="infinite_zero_probability").length;
   const losses=events.map(x=>x.metrics.log_loss).filter(x=>typeof x==="number"&&Number.isFinite(x));
   const accuracies=events.map(x=>x.metrics.selected_outcome_accuracy).filter(x=>x===0||x===1);
   const ready=rows.length>=minSampleSize;
   const avg=values=>values.length?round(values.reduce((a,b)=>a+b,0)/values.length):null;
   return {model:group.model,market_key:group.market_key,sample_size:rows.length,minimum_sample_size:minSampleSize,status:ready?"reportable":"insufficient_sample",metrics:ready?{mean_brier_score:avg(scores),mean_log_loss:zeroLoss?null:avg(losses),infinite_log_loss_events:zeroLoss,selected_outcome_accuracy:avg(accuracies),accuracy_sample_size:accuracies.length}:null,coverage:{first_forecast_at:rows.map(x=>x.generated_at).filter(Boolean).sort()[0]||null,last_forecast_at:rows.map(x=>x.generated_at).filter(Boolean).sort().slice(-1)[0]||null}};
  }).sort((a,b)=>a.model.name.localeCompare(b.model.name)||a.model.version.localeCompare(b.model.version)||a.market_key.localeCompare(b.market_key));
  return {ok:true,report_version:"1.0",generated_at:typeof options.generatedAt==="string"?options.generatedAt:null,minimum_sample_size:minSampleSize,record_count:records.length,eligible_count:[...groups.values()].reduce((n,g)=>n+g.items.length,0),excluded_count:excluded,duplicate_settlement_count:duplicates,groups:reports,integrity:{pre_match_status:"not_assessed",pre_match_performance_claims_allowed:false,calibration_status:"not_evaluated",calibration_bins:null,notes:["Forecast-time versus fixture-kickoff ordering is not available in this input contract.","Calibration requires a separately approved reliability and sample-size protocol.","Summaries are descriptive and do not establish future performance."]}};
 }
 return Object.freeze({buildReport});
});
