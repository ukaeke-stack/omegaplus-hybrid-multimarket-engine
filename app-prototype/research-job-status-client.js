/* APP-28: provider-neutral status retrieval boundary. No endpoint, polling loop or network transport is assumed. */
(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchJobStatusClient=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const SAFE_FAILURES=new Set(["timeout","network_error","unauthenticated","forbidden","not_found","rate_limited","service_unavailable","invalid_response"]);
 const isRecord=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
 function createResearchJobStatusClient(options){
  const config=options||{};
  const retrieveStatus=config.retrieveStatus;
  const validateResponse=config.validateResponse;
  const validateTransition=config.validateTransition;
  if(typeof retrieveStatus!=="function")throw new Error("An approved status-retrieval adapter is required.");
  if(typeof validateResponse!=="function")throw new Error("A research-job response validator is required.");
  if(typeof validateTransition!=="function")throw new Error("A research-job transition validator is required.");
  const generations=new Map();
  const keyFor=(requestId,jobId,accountScopeId)=>JSON.stringify([accountScopeId||"default",requestId,jobId]);
  function invalidate(identity){
   if(!isRecord(identity)||typeof identity.request_id!=="string"||identity.request_id.trim().length===0||typeof identity.job_id!=="string"||identity.job_id.trim().length===0)return {ok:false,status:"invalid_identity"};
   const scope=typeof identity.account_scope_id==="string"&&identity.account_scope_id.trim()?identity.account_scope_id.trim():"default";
   const key=keyFor(identity.request_id,identity.job_id,scope);
   generations.set(key,(generations.get(key)||0)+1);
   return {ok:true};
  }
  async function getStatus(input){
   if(!isRecord(input)||typeof input.request_id!=="string"||!input.request_id.trim()||typeof input.job_id!=="string"||!input.job_id.trim()||(input.account_scope_id!==undefined&&(typeof input.account_scope_id!=="string"||!input.account_scope_id.trim())))return {ok:false,status:"invalid_identity",error:{code:"invalid_identity"}};
   const identity={request_id:input.request_id,job_id:input.job_id};
   const scope=typeof input.account_scope_id==="string"?input.account_scope_id.trim():"default";
   const key=keyFor(identity.request_id,identity.job_id,scope);
   const generation=(generations.get(key)||0)+1;
   generations.set(key,generation);
   if(input.signal&&input.signal.aborted)return {ok:false,status:"cancelled",error:{code:"cancelled"}};
   let envelope;
   try{
    envelope=await retrieveStatus({request_id:identity.request_id,job_id:identity.job_id,account_scope_id:scope,signal:input.signal});
   }catch(error){
    if(input.signal&&input.signal.aborted)return {ok:false,status:"cancelled",error:{code:"cancelled"}};
    const code=error&&SAFE_FAILURES.has(error.code)?error.code:"network_error";
    return {ok:false,status:code,error:{code}};
   }
   if(generations.get(key)!==generation)return {ok:false,status:"stale_response",error:{code:"stale_response"}};
   if(input.signal&&input.signal.aborted)return {ok:false,status:"cancelled",error:{code:"cancelled"}};
   if(!isRecord(envelope)||envelope.ok!==true||!Object.prototype.hasOwnProperty.call(envelope,"data")){
    const rawCode=isRecord(envelope)&&isRecord(envelope.error)?envelope.error.code:"";
    const code=SAFE_FAILURES.has(rawCode)?rawCode:"invalid_response";
    return {ok:false,status:code,error:{code}};
   }
   let validation;
   try{validation=validateResponse(envelope.data);}catch(_){return {ok:false,status:"invalid_response",error:{code:"invalid_response"}};}
   if(!validation||validation.valid!==true)return {ok:false,status:"invalid_response",error:{code:"invalid_response"}};
   if(envelope.data.request_id!==identity.request_id||envelope.data.job_id!==identity.job_id)return {ok:false,status:"identity_mismatch",error:{code:"identity_mismatch"}};
   if(input.previous){
    let transition;
    try{transition=validateTransition(input.previous,envelope.data);}catch(_){return {ok:false,status:"invalid_transition",error:{code:"invalid_transition"}};}
    if(!transition||transition.valid!==true)return {ok:false,status:"invalid_transition",error:{code:"invalid_transition"}};
   }
   return {ok:true,status:"retrieved",data:envelope.data};
  }
  return Object.freeze({getStatus,invalidate});
 }
 return Object.freeze({createResearchJobStatusClient});
});
