/* APP-24: paired-cohort benchmark comparisons with uncertainty safeguards. */
(function(root,factory){
 const api=factory(root);
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaForecastBenchmark=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(root){
 "use strict";
 const isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const round=v=>Number(v.toFixed(8));
 function hash(text){let h=2166136261;for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,16777619);}return h>>>0;}
 function random(seed){let x=seed>>>0;return ()=>{x=(Math.imul(1664525,x)+1013904223)>>>0;return x/4294967296;};}
 function interval(values,seed,iterations){
  const rng=random(seed),means=[];
  for(let i=0;i<iterations;i++){let total=0;for(let j=0;j<values.length;j++)total+=values[Math.floor(rng()*values.length)];means.push(total/values.length);}
  means.sort((a,b)=>a-b);
  return {lower:round(means[Math.floor((iterations-1)*.025)]),upper:round(means[Math.ceil((iterations-1)*.975)])};
 }
 function buildComparisons(records,options){
  if(!Array.isArray(records))return {ok:false,code:"records_array_required"};
  options=isRecord(options)?options:{};
  const minPairedSampleSize=Number.isInteger(options.minPairedSampleSize)&&options.minPairedSampleSize>=2&&options.minPairedSampleSize<=10000?options.minPairedSampleSize:30;
  const iterations=Number.isInteger(options.bootstrapIterations)&&options.bootstrapIterations>=500&&options.bootstrapIterations<=10000?options.bootstrapIterations:2000;
  const evaluation=root&&root.OmegaForecastEvaluation;
  if(!evaluation)return {ok:false,code:"evaluation_contract_unavailable"};
  const events=new Map(),seen=new Set();let excluded=0,duplicates=0;
  for(const item of records){
   if(!isRecord(item)||!isRecord(item.snapshot)||!isRecord(item.snapshot.result)||!isRecord(item.snapshot.result.model)||!isRecord(item.settlement)){excluded++;continue;}
   const settlement=item.settlement,result=item.snapshot.result,model=result.model;
   if(typeof settlement.settlement_id!=="string"||!settlement.settlement_id.trim()){excluded++;continue;}
   if(seen.has(settlement.settlement_id)){duplicates++;excluded++;continue;}seen.add(settlement.settlement_id);
   const reconciled=evaluation.reconcile(item.snapshot,settlement);
   if(!reconciled.ok||!reconciled.eligible){excluded++;continue;}
   const name=typeof model.name==="string"&&model.name.trim()?model.name.trim():"unknown";
   const version=typeof model.version==="string"&&model.version.trim()?model.version.trim():"unknown";
   const modelKey=name+"@"+version;
   const eventKey=settlement.market_key+"|"+settlement.fixture_id+"|"+settlement.actual_outcome_key;
   if(!events.has(eventKey))events.set(eventKey,{market_key:settlement.market_key,fixture_id:settlement.fixture_id,actual_outcome_key:settlement.actual_outcome_key,models:new Map()});
   const event=events.get(eventKey);
   if(event.models.has(modelKey)){excluded++;duplicates++;continue;}
   event.models.set(modelKey,{model:{name,version},brier:reconciled.metrics.brier_score_mean_squared_error});
  }
  const byMarket=new Map();
  for(const event of events.values()){
   const keys=[...event.models.keys()].sort();
   for(let i=0;i<keys.length;i++)for(let j=i+1;j<keys.length;j++){
    const a=event.models.get(keys[i]),b=event.models.get(keys[j]),pairKey=event.market_key+"|"+keys[i]+"|"+keys[j];
    if(!byMarket.has(pairKey))byMarket.set(pairKey,{market_key:event.market_key,model_a:a.model,model_b:b.model,differences:[]});
    byMarket.get(pairKey).differences.push(round(a.brier-b.brier));
   }
  }
  const comparisons=[...byMarket.values()].map(pair=>{
   const diffs=pair.differences,n=diffs.length,mean=diffs.reduce((a,b)=>a+b,0)/n;
   const ready=n>=minPairedSampleSize;
   const ci=ready?interval(diffs,hash(pair.market_key+"|"+pair.model_a.name+"@"+pair.model_a.version+"|"+pair.model_b.name+"@"+pair.model_b.version),iterations):null;
   return {market_key:pair.market_key,model_a:pair.model_a,model_b:pair.model_b,paired_sample_size:n,status:ready?"descriptive_interval_available":"insufficient_paired_sample",brier_difference_a_minus_b:ready?round(mean):null,bootstrap_95_percentile_interval:ci,interpretation:ready?(ci.lower>0?"A has higher mean Brier loss in this paired sample; interval is descriptive, not a significance or superiority claim.":ci.upper<0?"A has lower mean Brier loss in this paired sample; interval is descriptive, not a significance or superiority claim.":"Interval includes zero; direction is inconclusive in this sample."):"No comparison metric is exposed below the paired sample threshold."};
  }).sort((a,b)=>a.market_key.localeCompare(b.market_key)||a.model_a.name.localeCompare(b.model_a.name)||a.model_a.version.localeCompare(b.model_a.version));
  return {ok:true,report_version:"1.0",comparison_method:"paired_fixture_market_actual_outcome_bootstrap_mean_brier_difference",minimum_paired_sample_size:minPairedSampleSize,bootstrap_iterations:iterations,eligible_unique_events:events.size,excluded_count:excluded,duplicate_count:duplicates,comparisons,guardrails:{cross_market_comparison:false,unpaired_comparison:false,causal_claims_allowed:false,statistical_significance_claims_allowed:false,model_superiority_claims_allowed:false,notes:["Only exact shared fixture, market and verified actual-outcome cohorts are paired.","Lower Brier score is better; difference is model A minus model B.","Intervals are descriptive percentile bootstrap intervals, not hypothesis tests.","No comparison is reported below the configured paired sample threshold."]}};
 }
 return Object.freeze({buildComparisons});
});
