/* APP-21: append-only, session-scoped forecast observation history and comparison. */
(function(root,factory){
 const api=factory(root);
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaForecastHistory=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(root){
 "use strict";
 const STORAGE_KEY="omegaplus.forecast-history.v1";
 const clone=value=>JSON.parse(JSON.stringify(value));
 const isRecord=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
 function validators(){
  const jobs=root&&root.ResearchJobResponse;
  const results=root&&root.ForecastResultContract;
  if(!jobs||!results)throw new Error("forecast_history_validators_unavailable");
  return {jobs,results};
 }
 function validateJob(job){
  const {jobs,results}=validators(),checked=jobs.validateResponse(job);
  if(!checked.valid)return {valid:false,code:"invalid_job_response",errors:checked.errors};
  if(job.status==="completed"){
   const result=results.validateForecastResult(job.result);
   if(!result.valid)return {valid:false,code:"invalid_forecast_result",errors:result.errors};
   if(job.result.request_id!==job.request_id)return {valid:false,code:"request_identity_mismatch",errors:[]};
  }
  return {valid:true,code:null,errors:[]};
 }
 function createForecastHistory(options){
  options=isRecord(options)?options:{};
  const storage=options.storage&&typeof options.storage.getItem==="function"&&typeof options.storage.setItem==="function"?options.storage:null;
  const now=typeof options.now==="function"?options.now:()=>new Date().toISOString();
  let entries=[],persistence=storage?"session":"memory";
  function hydrate(){
   if(!storage)return;
   try{
    const raw=storage.getItem(STORAGE_KEY);
    if(!raw)return;
    const parsed=JSON.parse(raw);
    if(!Array.isArray(parsed))throw new Error("invalid_history_shape");
    const restored=[];
    for(const item of parsed){
     if(!isRecord(item)||typeof item.recorded_at!=="string"||typeof item.history_id!=="string"||!validateJob(item.job).valid)continue;
     const prior=[...restored].reverse().find(x=>x.job.job_id===item.job.job_id);
     if(prior&&!validators().jobs.validateTransition(prior.job,item.job).valid)continue;
     if(!restored.some(x=>x.history_id===item.history_id))restored.push(clone(item));
    }
    entries=restored;
   }catch(_){entries=[];persistence="memory_fallback";}
  }
  function persist(){
   if(!storage)return;
   try{storage.setItem(STORAGE_KEY,JSON.stringify(entries));persistence="session";}
   catch(_){persistence="memory_fallback";}
  }
  function list(filters){
   const f=isRecord(filters)?filters:{};
   return entries.filter(item=>(!f.request_id||item.job.request_id===f.request_id)&&(!f.status||item.job.status===f.status)).map(clone);
  }
  function append(job){
   const checked=validateJob(job);
   if(!checked.valid)return {ok:false,code:checked.code,errors:checked.errors};
   const previous=[...entries].reverse().find(item=>item.job.job_id===job.job_id);
   const historyId=job.job_id+"@"+job.updated_at+"@"+job.status;
   const existing=entries.find(item=>item.history_id===historyId);
   if(existing){
    return JSON.stringify(existing.job)===JSON.stringify(job)?{ok:true,duplicate:true,entry:clone(existing),persistence}:{ok:false,code:"observation_identity_conflict"};
   }
   if(previous){
    const transition=validators().jobs.validateTransition(previous.job,job);
    if(!transition.valid)return {ok:false,code:"invalid_job_transition",errors:transition.errors};
   }
   const entry={history_id:historyId,recorded_at:now(),job:clone(job)};
   entries.push(entry);persist();
   return {ok:true,duplicate:false,entry:clone(entry),persistence};
  }
  function compare(requestId){
   if(typeof requestId!=="string"||!requestId.trim())return {ok:false,code:"request_id_required"};
   const completed=entries.filter(item=>item.job.request_id===requestId&&item.job.status==="completed");
   if(completed.length<2)return {ok:false,code:"insufficient_completed_snapshots",available:completed.length};
   const older=completed[completed.length-2],newer=completed[completed.length-1];
   const before=older.job.result,after=newer.job.result;
   const beforeModel=before.model,afterModel=after.model;
   const oldFixtures=new Map(before.forecasts.map(f=>[f.fixture_id,f]));
   const newFixtures=new Map(after.forecasts.map(f=>[f.fixture_id,f]));
   const fixtureIds=[...new Set([...oldFixtures.keys(),...newFixtures.keys()])];
   const fixtures=fixtureIds.map(fixtureId=>{
    const a=oldFixtures.get(fixtureId),b=newFixtures.get(fixtureId);
    if(!a||!b)return {fixture_id:fixtureId,status:a?"removed":"added",markets:[]};
    const oldMarkets=new Map(a.markets.map(m=>[m.market_key,m])),newMarkets=new Map(b.markets.map(m=>[m.market_key,m]));
    const keys=[...new Set([...oldMarkets.keys(),...newMarkets.keys()])];
    const markets=keys.map(marketKey=>{
     const x=oldMarkets.get(marketKey),y=newMarkets.get(marketKey);
     if(!x||!y)return {market_key:marketKey,status:x?"removed":"added",probabilities:[],confidence:{status:"not_comparable"},uncertainty:{before:x?.uncertainty?.level??null,after:y?.uncertainty?.level??null},selected_outcome:{before:x?.selected_outcome_key??null,after:y?.selected_outcome_key??null}};
     const oldOutcomes=new Map(x.outcomes.map(o=>[o.key,o.probability])),newOutcomes=new Map(y.outcomes.map(o=>[o.key,o.probability]));
     const outcomes=[...new Set([...oldOutcomes.keys(),...newOutcomes.keys()])].map(key=>{
      const p=oldOutcomes.get(key),q=newOutcomes.get(key);
      return {key,before:p??null,after:q??null,delta:p===undefined||q===undefined?null:Number((q-p).toFixed(6)),status:p===undefined?"added":q===undefined?"removed":"compared"};
     });
     const confidence=x.confidence&&y.confidence?{status:"compared",before:x.confidence.score,after:y.confidence.score,delta:Number((y.confidence.score-x.confidence.score).toFixed(6)),basis_changed:x.confidence.basis!==y.confidence.basis}:{status:"not_comparable",before:x.confidence?.score??null,after:y.confidence?.score??null};
     return {market_key:marketKey,status:"compared",probabilities:outcomes,confidence,uncertainty:{before:x.uncertainty.level,after:y.uncertainty.level,changed:x.uncertainty.level!==y.uncertainty.level},selected_outcome:{before:x.selected_outcome_key??null,after:y.selected_outcome_key??null,changed:(x.selected_outcome_key??null)!==(y.selected_outcome_key??null)}};
    });
    return {fixture_id:fixtureId,status:"compared",markets};
   });
   return {ok:true,request_id:requestId,older:{history_id:older.history_id,recorded_at:older.recorded_at,job_id:older.job.job_id,updated_at:older.job.updated_at,result_id:before.result_id},newer:{history_id:newer.history_id,recorded_at:newer.recorded_at,job_id:newer.job.job_id,updated_at:newer.job.updated_at,result_id:after.result_id},model:{before:{name:beforeModel.name,version:beforeModel.version,calibration:beforeModel.calibration.status},after:{name:afterModel.name,version:afterModel.version,calibration:afterModel.calibration.status},version_changed:beforeModel.name!==afterModel.name||beforeModel.version!==afterModel.version,calibration_changed:beforeModel.calibration.status!==afterModel.calibration.status},provenance:{before_data_as_of:before.provenance.data_as_of,after_data_as_of:after.provenance.data_as_of},fixtures};
  }
  function summary(){
   const counts={accepted:0,queued:0,processing:0,completed:0,failed:0,abstained:0};
   entries.forEach(item=>{counts[item.job.status]=(counts[item.job.status]||0)+1;});
   return {total:entries.length,counts,persistence};
  }
  hydrate();
  return Object.freeze({append,list,compare,summary,clear:()=>{entries=[];persist();return summary();}});
 }
 return Object.freeze({STORAGE_KEY,validateJob,createForecastHistory});
});
