/* APP-21: append-only repository boundary for validated completed forecast results.
 * Persistence is supplied by an injected adapter; this module performs no I/O itself.
 */
(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaForecastResultRepository=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const STORE_VERSION="1.0";
 const isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const clone=v=>JSON.parse(JSON.stringify(v));
 const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 const validDate=v=>typeof v==="string"&&Number.isFinite(Date.parse(v))&&/^\\d{4}-\\d{2}-\\d{2}T/.test(v);
 function validateStoredRecord(record,validateResult){
  if(!isRecord(record))return {valid:false,errors:["record_must_be_object"]};
  const keys=["schema_version","result_id","request_id","job_id","stored_at","result"];
  if(Object.keys(record).some(k=>!keys.includes(k))||keys.some(k=>!(k in record)))return {valid:false,errors:["invalid_record_shape"]};
  if(record.schema_version!==STORE_VERSION)return {valid:false,errors:["unsupported_record_version"]};
  for(const key of ["result_id","request_id","job_id"])if(typeof record[key]!=="string"||!record[key].trim()||record[key].length>128)return {valid:false,errors:["invalid_"+key]};
  if(!validDate(record.stored_at))return {valid:false,errors:["invalid_stored_at"]};
  if(!isRecord(record.result)||record.result.result_id!==record.result_id||record.result.request_id!==record.request_id)return {valid:false,errors:["record_result_identity_mismatch"]};
  const checked=validateResult(record.result);
  if(!checked.valid)return {valid:false,errors:["stored_result_invalid",...checked.errors.map(e=>e.code||String(e))]};
  return {valid:true,errors:[]};
 }
 function createForecastResultRepository(options){
  const config=options||{},validateResult=config.validateResult,validateJob=config.validateJob;
  const adapter=config.adapter||createMemoryAdapter();
  const clock=config.clock||(()=>new Date().toISOString());
  if(typeof validateResult!=="function"||typeof validateJob!=="function")throw new Error("Job and result validators are required.");
  for(const method of ["readAll","writeAll"])if(!adapter||typeof adapter[method]!=="function")throw new Error("A compatible repository adapter is required.");
  function read(){
   const records=adapter.readAll();
   if(!Array.isArray(records))throw new Error("Forecast result repository data is malformed.");
   const resultIds=new Set(),requestIds=new Set(),jobIds=new Set();
   records.forEach(record=>{
    const check=validateStoredRecord(record,validateResult);
    if(!check.valid)throw new Error("Forecast result repository contains an invalid record: "+check.errors.join(","));
    if(resultIds.has(record.result_id)||requestIds.has(record.request_id)||jobIds.has(record.job_id))throw new Error("Forecast result repository contains duplicate identities.");
    resultIds.add(record.result_id);requestIds.add(record.request_id);jobIds.add(record.job_id);
   });
   return records;
  }
  function insertCompleted(job){
   const jobCheck=validateJob(job);
   if(!jobCheck.valid)return {ok:false,inserted:false,error:{code:"invalid_job_response",details:jobCheck.errors}};
   if(job.status!=="completed")return {ok:false,inserted:false,error:{code:"completed_job_required"}};
   const resultCheck=validateResult(job.result);
   if(!resultCheck.valid)return {ok:false,inserted:false,error:{code:"invalid_forecast_result",details:resultCheck.errors}};
   if(job.result.request_id!==job.request_id)return {ok:false,inserted:false,error:{code:"request_identity_mismatch"}};
   const records=read();
   const prior=records.find(r=>r.result_id===job.result.result_id||r.request_id===job.request_id||r.job_id===job.job_id);
   if(prior){
    if(prior.result_id===job.result.result_id&&prior.request_id===job.request_id&&prior.job_id===job.job_id&&same(prior.result,job.result))
     return {ok:true,inserted:false,idempotent:true,record:clone(prior)};
    return {ok:false,inserted:false,error:{code:"duplicate_identity_conflict"}};
   }
   const record={schema_version:STORE_VERSION,result_id:job.result.result_id,request_id:job.request_id,job_id:job.job_id,stored_at:clock(),result:clone(job.result)};
   const recordCheck=validateStoredRecord(record,validateResult);
   if(!recordCheck.valid)return {ok:false,inserted:false,error:{code:"invalid_repository_record",details:recordCheck.errors}};
   adapter.writeAll([...records,record]);
   return {ok:true,inserted:true,idempotent:false,record:clone(record)};
  }
  function getByResultId(id){const r=read().find(x=>x.result_id===id);return r?clone(r):null;}
  function getByRequestId(id){const r=read().find(x=>x.request_id===id);return r?clone(r):null;}
  function getByJobId(id){const r=read().find(x=>x.job_id===id);return r?clone(r):null;}
  function list(filters){
   const f=isRecord(filters)?filters:{};
   return read().filter(r=>(f.request_id===undefined||r.request_id===f.request_id)&&(f.job_id===undefined||r.job_id===f.job_id)).map(clone);
  }
  return Object.freeze({insertCompleted,getByResultId,getByRequestId,getByJobId,list,count:()=>read().length});
 }
 function createMemoryAdapter(initial){
  let records=Array.isArray(initial)?clone(initial):[];
  return Object.freeze({readAll:()=>clone(records),writeAll:next=>{if(!Array.isArray(next))throw new Error("Repository write requires an array.");records=clone(next);}});
 }
 function createStorageAdapter(storage,key){
  if(!storage||typeof storage.getItem!=="function"||typeof storage.setItem!=="function")throw new Error("A compatible storage adapter is required.");
  const storageKey=key||"omegaplus.forecast-results.v1";
  function read(){
   const raw=storage.getItem(storageKey);
   if(raw===null||raw==="")return [];
   let parsed;try{parsed=JSON.parse(raw);}catch(_){throw new Error("Stored forecast result data is not valid JSON.");}
   if(!isRecord(parsed)||parsed.schema_version!==STORE_VERSION||!Array.isArray(parsed.records))throw new Error("Stored forecast result data has an unsupported or malformed envelope.");
   return parsed.records;
  }
  return Object.freeze({
   readAll:()=>clone(read()),
   writeAll:records=>{if(!Array.isArray(records))throw new Error("Repository write requires an array.");storage.setItem(storageKey,JSON.stringify({schema_version:STORE_VERSION,records:clone(records)}));}
  });
 }
 return Object.freeze({STORE_VERSION,validateStoredRecord,createForecastResultRepository,createMemoryAdapter,createStorageAdapter});
});
