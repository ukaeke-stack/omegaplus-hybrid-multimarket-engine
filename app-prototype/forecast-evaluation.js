/* APP-23: deterministic evaluation of a validated forecast against independently verified final outcomes. */
(function(root,factory){const api=factory();if(typeof module==="object"&&module.exports)module.exports=api;if(root)root.OmegaForecastEvaluation=api;})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const nonEmpty=(v,max=160)=>typeof v==="string"&&v.trim().length>0&&v.length<=max;
 const date=v=>typeof v==="string"&&Number.isFinite(Date.parse(v))&&/^\d{4}-\d{2}-\d{2}T/.test(v);
 const clone=v=>JSON.parse(JSON.stringify(v));
 const SOURCE_TYPES=["fixture_provider","manual"];
 function validateActualOutcome(v){
  const errors=[],fail=(path,code)=>errors.push({path,code});
  if(!isRecord(v))return{valid:false,errors:[{path:"$",code:"object_required"}]};
  const keys=["schema_version","fixture_id","market_key","actual_outcome_key","status","verified_at","source"];
  if(Object.keys(v).some(k=>!keys.includes(k)))fail("$","unsupported_property");
  if(v.schema_version!=="1.0")fail("$.schema_version","unsupported_version");
  if(!nonEmpty(v.fixture_id))fail("$.fixture_id","non_empty_string_required");
  if(!nonEmpty(v.market_key,80))fail("$.market_key","non_empty_string_required");
  if(!nonEmpty(v.actual_outcome_key,80))fail("$.actual_outcome_key","non_empty_string_required");
  if(v.status!=="final")fail("$.status","final_result_required");
  if(!date(v.verified_at))fail("$.verified_at","date_time_required");
  const s=v.source;
  if(!isRecord(s)||Object.keys(s).some(k=>!["source_id","source_type","retrieved_at"].includes(k))||!nonEmpty(s.source_id)||!SOURCE_TYPES.includes(s.source_type)||!date(s.retrieved_at))fail("$.source","verified_source_provenance_required");
  return{valid:errors.length===0,errors};
 }
 function evaluateForecast(result,actual,options){
  const config=options||{},checkResult=config.validateResult?.(result),checkActual=validateActualOutcome(actual);
  if(typeof config.validateResult!=="function")throw new Error("A forecast-result validator is required.");
  if(!checkResult.valid)return{ok:false,error:{code:"invalid_forecast_result",details:checkResult.errors}};
  if(!checkActual.valid)return{ok:false,error:{code:"invalid_actual_outcome",details:checkActual.errors}};
  const fixture=(result.forecasts||[]).find(f=>f.fixture_id===actual.fixture_id);
  if(!fixture)return{ok:false,error:{code:"forecast_fixture_not_found"}};
  const market=(fixture.markets||[]).find(m=>m.market_key===actual.market_key);
  if(!market)return{ok:false,error:{code:"forecast_market_not_found"}};
  const outcomes=market.outcomes.map(o=>({key:o.key,probability:o.probability}));
  const actualOutcome=outcomes.find(o=>o.key===actual.actual_outcome_key);
  if(!actualOutcome)return{ok:false,error:{code:"actual_outcome_not_in_forecast_space"}};
  const winner=outcomes.reduce((best,current)=>current.probability>best.probability?current:best,outcomes[0]);
  const brier=outcomes.reduce((sum,o)=>sum+Math.pow(o.probability-(o.key===actual.actual_outcome_key?1:0),2),0);
  const logLoss=-Math.log(Math.max(actualOutcome.probability,1e-15));
  const selected=market.selected_outcome_key||winner.key;
  const clock=config.clock||(()=>new Date().toISOString()),evaluatedAt=clock();
  if(!date(evaluatedAt))return{ok:false,error:{code:"invalid_evaluation_timestamp"}};
  const snapshot={schema_version:"1.0",evaluation_id:config.evaluationId||("eval-"+result.result_id+"-"+actual.fixture_id+"-"+actual.market_key),result_id:result.result_id,request_id:result.request_id,fixture_id:actual.fixture_id,market_key:actual.market_key,evaluated_at:evaluatedAt,forecast:{generated_at:result.generated_at,model:clone(result.model),outcomes:clone(outcomes),selected_outcome_key:selected,most_likely_outcome_key:winner.key},actual:{outcome_key:actual.actual_outcome_key,status:actual.status,verified_at:actual.verified_at,source:clone(actual.source)},metrics:{brier_score:Number(brier.toFixed(12)),log_loss:Number(logLoss.toFixed(12)),most_likely_correct:winner.key===actual.actual_outcome_key,selection_correct:selected===actual.actual_outcome_key}};
  return{ok:true,evaluation:snapshot};
 }
 function summarize(records){
  if(!Array.isArray(records))throw new Error("Evaluation records must be an array.");
  if(!records.length)return{count:0,accuracy:null,mean_brier_score:null,mean_log_loss:null};
  return{count:records.length,accuracy:records.filter(r=>r.metrics.most_likely_correct).length/records.length,mean_brier_score:records.reduce((s,r)=>s+r.metrics.brier_score,0)/records.length,mean_log_loss:records.reduce((s,r)=>s+r.metrics.log_loss,0)/records.length};
 }
 return Object.freeze({validateActualOutcome,evaluateForecast,summarize});
});
