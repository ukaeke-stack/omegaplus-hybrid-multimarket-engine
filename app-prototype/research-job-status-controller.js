/* APP-28: UI orchestration for provider-neutral research-job status retrieval. */
(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchJobStatusController=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const isRecord=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
 const safeStates=new Set(["retrieved","invalid_identity","cancelled","stale_response","identity_mismatch","invalid_response","invalid_transition","timeout","network_error","unauthenticated","forbidden","not_found","rate_limited","service_unavailable"]);
 function createResearchJobStatusController(options){
  const config=options||{};
  const client=config.client||null;
  // Inject this opaque scope from the authenticated session; never from a form field.
  const accountScopeId=typeof config.accountScopeId==="string"&&config.accountScopeId.trim()?config.accountScopeId.trim():"default";
  const onChange=typeof config.onChange==="function"?config.onChange:()=>{};
  let sequence=0,previous=null,previousIdentity=null;
  let state=Object.freeze({phase:client?"idle":"unconfigured",status:client?"idle":"provider_adapter_unconfigured",data:null,error:null});
  function snapshot(){return Object.freeze({...state});}
  function publish(next){state=Object.freeze(next);try{onChange(snapshot());}catch(_){}return snapshot();}
  async function retrieve(identity,signal){
   const current=++sequence;
   const requestId=isRecord(identity)&&typeof identity.request_id==="string"?identity.request_id.trim():"";
   const jobId=isRecord(identity)&&typeof identity.job_id==="string"?identity.job_id.trim():"";
   if(!requestId||!jobId)return publish({phase:"blocked",status:"invalid_identity",data:null,error:{code:"invalid_identity"}});
   if(!client||typeof client.getStatus!=="function")return publish({phase:"blocked",status:"provider_adapter_unconfigured",data:null,error:null});
   const identityKey=JSON.stringify([accountScopeId,requestId,jobId]);
   if(previousIdentity!==identityKey)previous=null;
   publish({phase:"loading",status:"retrieving",data:previous,error:null});
   let result;
   try{result=await client.getStatus({request_id:requestId,job_id:jobId,account_scope_id:accountScopeId,previous,signal});}
   catch(_){result={ok:false,status:"network_error",error:{code:"network_error"}};}
   if(current!==sequence)return {phase:"stale",status:"stale_response",data:null,error:{code:"stale_response"}};
   if(!isRecord(result)||result.ok!==true||!isRecord(result.data)){
    const status=isRecord(result)&&safeStates.has(result.status)?result.status:"invalid_response";
    return publish({phase:"error",status,data:null,error:{code:status}});
   }
   if(result.data.request_id!==requestId||result.data.job_id!==jobId)return publish({phase:"error",status:"identity_mismatch",data:null,error:{code:"identity_mismatch"}});
   previous=result.data;previousIdentity=identityKey;
   return publish({phase:"ready",status:"retrieved",data:result.data,error:null});
  }
  function invalidate(identity){
   sequence++;
   if(client&&typeof client.invalidate==="function")client.invalidate({...identity,account_scope_id:accountScopeId});
   previous=null;previousIdentity=null;
   return publish({phase:"cancelled",status:"cancelled",data:null,error:null});
  }
  function reset(){sequence++;previous=null;previousIdentity=null;return publish({phase:client?"idle":"unconfigured",status:client?"idle":"provider_adapter_unconfigured",data:null,error:null});}
  return Object.freeze({retrieve,invalidate,reset,getState:snapshot});
 }
 return Object.freeze({createResearchJobStatusController});
});
