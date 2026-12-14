/* APP-23: append-only evaluation ledger. Inject persistence; no network or result fetching. */
(function(root,factory){const api=factory();if(typeof module==="object"&&module.exports)module.exports=api;if(root)root.OmegaForecastEvaluationRepository=api;})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const clone=v=>JSON.parse(JSON.stringify(v)),isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v),same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 function createMemoryAdapter(initial){let rows=Array.isArray(initial)?clone(initial):[];return Object.freeze({readAll:()=>clone(rows),writeAll:v=>{if(!Array.isArray(v))throw new Error("Evaluation write requires an array.");rows=clone(v);}});}
 function createEvaluationRepository(options){
  const c=options||{},adapter=c.adapter||createMemoryAdapter(),validate=c.validateEvaluation;
  if(typeof validate!=="function")throw new Error("Evaluation validator is required.");
  if(typeof adapter.readAll!=="function"||typeof adapter.writeAll!=="function")throw new Error("Evaluation adapter is invalid.");
  function read(){const rows=adapter.readAll();if(!Array.isArray(rows))throw new Error("Evaluation ledger is malformed.");const ids=new Set();for(const row of rows){const checked=validate(row);if(!checked.valid)throw new Error("Evaluation ledger contains an invalid record.");if(ids.has(row.evaluation_id))throw new Error("Evaluation ledger contains duplicate IDs.");ids.add(row.evaluation_id);}return rows;}
  function append(evaluation){const checked=validate(evaluation);if(!checked.valid)return{ok:false,error:{code:"invalid_evaluation",details:checked.errors}};const rows=read(),prior=rows.find(r=>r.evaluation_id===evaluation.evaluation_id);if(prior){if(same(prior,evaluation))return{ok:true,inserted:false,idempotent:true,record:clone(prior)};return{ok:false,error:{code:"evaluation_identity_conflict"}};}rows.push(clone(evaluation));adapter.writeAll(rows);return{ok:true,inserted:true,idempotent:false,record:clone(evaluation)};}
  return Object.freeze({append,get:id=>{const r=read().find(x=>x.evaluation_id===id);return r?clone(r):null;},list:filters=>{const f=isRecord(filters)?filters:{};return read().filter(r=>(f.result_id===undefined||r.result_id===f.result_id)&&(f.market_key===undefined||r.market_key===f.market_key)&&(f.model_version===undefined||r.forecast.model.version===f.model_version)).map(clone);},count:()=>read().length});
 }
 function validateEvaluation(v){
  const errors=[];if(!isRecord(v))return{valid:false,errors:["object_required"]};
  const required=["schema_version","evaluation_id","result_id","request_id","fixture_id","market_key","evaluated_at","forecast","actual","metrics"];
  if(Object.keys(v).some(k=>!required.includes(k))||required.some(k=>!(k in v)))errors.push("invalid_shape");
  if(v.schema_version!=="1.0")errors.push("unsupported_version");
  for(const k of ["evaluation_id","result_id","request_id","fixture_id","market_key"])if(typeof v[k]!=="string"||!v[k].trim())errors.push("invalid_"+k);
  if(typeof v.evaluated_at!=="string"||!Number.isFinite(Date.parse(v.evaluated_at)))errors.push("invalid_evaluated_at");
  const f=v.forecast,a=v.actual,m=v.metrics;
  if(!isRecord(f)||typeof f.generated_at!=="string"||!Number.isFinite(Date.parse(f.generated_at))||!isRecord(f.model)||typeof f.model.name!=="string"||typeof f.model.version!=="string"||!Array.isArray(f.outcomes)||f.outcomes.length<2)errors.push("invalid_forecast_snapshot");
  else{
   const keys=new Set();let total=0;
   for(const o of f.outcomes){if(!isRecord(o)||typeof o.key!=="string"||!o.key.trim()||keys.has(o.key)||!Number.isFinite(o.probability)||o.probability<0||o.probability>1){errors.push("invalid_probability_snapshot");break;}keys.add(o.key);total+=o.probability;}
   if(Math.abs(total-1)>0.0001)errors.push("invalid_probability_sum");
   if(typeof f.selected_outcome_key!=="string"||!keys.has(f.selected_outcome_key)||typeof f.most_likely_outcome_key!=="string"||!keys.has(f.most_likely_outcome_key))errors.push("invalid_forecast_selection");
   if(isRecord(a)&&!keys.has(a.outcome_key))errors.push("actual_outcome_not_in_forecast_space");
  }
  if(!isRecord(a)||typeof a.outcome_key!=="string"||a.status!=="final"||typeof a.verified_at!=="string"||!Number.isFinite(Date.parse(a.verified_at))||!isRecord(a.source)||typeof a.source.source_id!=="string"||!a.source.source_id.trim()||!["fixture_provider","manual"].includes(a.source.source_type)||typeof a.source.retrieved_at!=="string"||!Number.isFinite(Date.parse(a.source.retrieved_at)))errors.push("invalid_final_outcome_snapshot");
  if(!isRecord(m)||!Number.isFinite(m.brier_score)||m.brier_score<0||!Number.isFinite(m.log_loss)||m.log_loss<0||typeof m.most_likely_correct!=="boolean"||typeof m.selection_correct!=="boolean")errors.push("invalid_metrics");
  else if(isRecord(f)&&Array.isArray(f.outcomes)&&isRecord(a)){
   const p=f.outcomes.find(o=>o.key===a.outcome_key),winner=f.outcomes.reduce((best,o)=>o.probability>best.probability?o:best,f.outcomes[0]);
   const brier=f.outcomes.reduce((sum,o)=>sum+Math.pow(o.probability-(o.key===a.outcome_key?1:0),2),0),loss=-Math.log(Math.max(p?.probability??0,1e-15));
   if(!p||Math.abs(m.brier_score-brier)>1e-9||Math.abs(m.log_loss-loss)>1e-9||m.most_likely_correct!==(winner.key===a.outcome_key)||m.selection_correct!==(f.selected_outcome_key===a.outcome_key))errors.push("metrics_do_not_match_snapshots");
  }
  return{valid:errors.length===0,errors};
 }
 return Object.freeze({createMemoryAdapter,createEvaluationRepository,validateEvaluation});
});
