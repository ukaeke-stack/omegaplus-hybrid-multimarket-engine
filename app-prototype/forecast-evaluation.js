/* APP-22: verified settlement reconciliation and deterministic forecast evaluation. */
(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaForecastEvaluation=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const nonEmpty=(v,max=160)=>typeof v==="string"&&v.trim().length>0&&v.length<=max;
 const validDate=v=>typeof v==="string"&&Number.isFinite(Date.parse(v))&&/^\\d{4}-\\d{2}-\\d{2}T/.test(v);
 const SOURCE_TYPES=["fixture_provider","statistics_provider","team_news","manual","other"];
 const NON_SETTLED=["void","postponed","abandoned","unverified"];
 function validateSettlement(value){
  const errors=[];
  const fail=(path,code)=>errors.push({path,code});
  if(!isRecord(value))return {valid:false,errors:[{path:"$",code:"object_required"}]};
  const allowed=["schema_version","settlement_id","fixture_id","result_id","market_key","status","actual_outcome_key","settled_at","verified","sources","reason"];
  Object.keys(value).forEach(k=>{if(!allowed.includes(k))fail("$."+k,"unsupported_property");});
  if(value.schema_version!=="1.0")fail("$.schema_version","unsupported_version");
  for(const k of ["settlement_id","fixture_id","result_id","market_key"])if(!nonEmpty(value[k]))fail("$."+k,"non_empty_string_required");
  if(!["settled",...NON_SETTLED].includes(value.status))fail("$.status","invalid_status");
  if(!Array.isArray(value.sources))fail("$.sources","array_required");
  else value.sources.forEach((s,i)=>{
   if(!isRecord(s)||Object.keys(s).some(k=>!["source_id","source_type","retrieved_at"].includes(k))||!nonEmpty(s.source_id)||!SOURCE_TYPES.includes(s.source_type)||(s.retrieved_at!==undefined&&!validDate(s.retrieved_at)))fail("$.sources["+i+"]","invalid_source");
  });
  if(value.status==="settled"){
   if(value.verified!==true)fail("$.verified","verified_settlement_required");
   if(!nonEmpty(value.actual_outcome_key,80))fail("$.actual_outcome_key","actual_outcome_required");
   if(!validDate(value.settled_at))fail("$.settled_at","date_time_required");
   if(!Array.isArray(value.sources)||value.sources.length===0)fail("$.sources","settlement_evidence_required");
   if(value.reason!==undefined)fail("$.reason","reason_not_allowed_for_settled");
  }else{
   if(value.verified!==false)fail("$.verified","non_settled_must_not_be_verified");
   for(const k of ["actual_outcome_key","settled_at"])if(value[k]!==undefined)fail("$."+k,"field_not_allowed_for_non_settled");
   if(value.reason!==undefined&&!nonEmpty(value.reason,500))fail("$.reason","invalid_reason");
  }
  return {valid:errors.length===0,errors};
 }
 function reconcile(snapshot,settlement){
  const checked=validateSettlement(settlement);
  if(!checked.valid)return {ok:false,code:"invalid_settlement",errors:checked.errors};
  if(settlement.status!=="settled")return {ok:true,eligible:false,status:settlement.status,reason:settlement.reason||null,metrics:null};
  if(!isRecord(snapshot)||!isRecord(snapshot.result)||!Array.isArray(snapshot.result.forecasts))return {ok:false,code:"forecast_snapshot_required"};
  const result=snapshot.result;
  if(result.result_id!==settlement.result_id)return {ok:false,code:"result_identity_mismatch"};
  const fixture=result.forecasts.find(f=>f.fixture_id===settlement.fixture_id);
  if(!fixture)return {ok:false,code:"fixture_not_in_forecast"};
  const market=fixture.markets.find(m=>m.market_key===settlement.market_key);
  if(!market)return {ok:false,code:"market_not_in_forecast"};
  const outcomes=market.outcomes;
  if(!Array.isArray(outcomes)||outcomes.length<2)return {ok:false,code:"forecast_outcomes_unavailable"};
  const actual=outcomes.find(o=>o.key===settlement.actual_outcome_key);
  if(!actual)return {ok:false,code:"actual_outcome_not_in_forecast"};
  const brier=outcomes.reduce((sum,o)=>sum+(o.probability-(o.key===actual.key?1:0))**2,0)/outcomes.length;
  const probability=actual.probability;
  return {ok:true,eligible:true,status:"settled",identity:{settlement_id:settlement.settlement_id,result_id:result.result_id,fixture_id:fixture.fixture_id,market_key:market.market_key},actual_outcome_key:actual.key,selected_outcome_key:market.selected_outcome_key??null,metrics:{brier_score_mean_squared_error:Number(brier.toFixed(8)),log_loss:probability===0?null:Number((-Math.log(probability)).toFixed(8)),log_loss_status:probability===0?"infinite_zero_probability":"finite",selected_outcome_accuracy:market.selected_outcome_key===undefined?null:market.selected_outcome_key===actual.key?1:0},evidence:{verified:settlement.verified,source_count:settlement.sources.length,settled_at:settlement.settled_at}};
 }
 function evaluate(items){
  if(!Array.isArray(items))return {ok:false,code:"reconciliations_array_required"};
  const eligible=items.filter(x=>isRecord(x)&&x.ok===true&&x.eligible===true&&isRecord(x.metrics));
  const excluded=items.length-eligible.length;
  if(!eligible.length)return {ok:true,sample_size:0,excluded_count:excluded,metrics:null,calibration_bins:null,reason:"no_verified_settlements"};
  const mean=key=>{const values=eligible.map(x=>x.metrics[key]).filter(v=>typeof v==="number"&&Number.isFinite(v));return values.length?Number((values.reduce((a,b)=>a+b,0)/values.length).toFixed(8)):null;};
  const accuracy=eligible.map(x=>x.metrics.selected_outcome_accuracy).filter(v=>v===0||v===1);
  const logLoss=eligible.map(x=>x.metrics.log_loss).filter(v=>typeof v==="number"&&Number.isFinite(v));
  const infinite=eligible.filter(x=>x.metrics.log_loss_status==="infinite_zero_probability").length;
  return {ok:true,sample_size:eligible.length,excluded_count:excluded,metrics:{brier_score_mean_squared_error:mean("brier_score_mean_squared_error"),mean_log_loss:infinite?null:logLoss.length?Number((logLoss.reduce((a,b)=>a+b,0)/logLoss.length).toFixed(8)):null,log_loss_infinite_events:infinite,selected_outcome_accuracy:accuracy.length?Number((accuracy.reduce((a,b)=>a+b,0)/accuracy.length).toFixed(8)):null,accuracy_sample_size:accuracy.length},calibration_bins:null,calibration_note:"Calibration bins are withheld; no minimum sample or bin-stability policy has been approved."};
 }
 return Object.freeze({validateSettlement,reconcile,evaluate});
});
