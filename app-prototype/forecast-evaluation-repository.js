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
  if(!Number.isFinite(Date.parse(v.evaluated_at)))errors.push("invalid_evaluated_at");
  if(!isRecord(v.forecast)||!Array.isArray(v.forecast.outcomes)||v.forecast.outcomes.length<2)errors.push("invalid_forecast_snapshot");
  else{const total=v.forecast.outcomes.reduce((s,o)=>s+(typeof o.probability==="number"?o.probability:NaN),0);if(v.forecast.outcomes.some(o=>!isRecord(o)||typeof o.key!=="string"||!Number.isFinite(o.probability)||o.probability<0||o.probability>1)||!Number.isFinite(total)||Math.abs(total-1)>0.0001)errors.push("invalid_probability_snapshot");}
  if(!isRecord(v.actual)||typeof v.actual.outcome_key!=="string"||v.actual.status!=="final"||!isRecord(v.actual.source))errors.push("invalid_final_outcome_snapshot");
  if(!isRecord(v.metrics)||!Number.isFinite(v.metrics.brier_score)||v.metrics.brier_score<0||!Number.isFinite(v.metrics.log_loss)||v.metrics.log_loss<0||typeof v.metrics.most_likely_correct!=="boolean"||typeof v.metrics.selection_correct!=="boolean")errors.push("invalid_metrics");
  return{valid:errors.length===0,errors};
 }
 return Object.freeze({createMemoryAdapter,createEvaluationRepository,validateEvaluation});
});
