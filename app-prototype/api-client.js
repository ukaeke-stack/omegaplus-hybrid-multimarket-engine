(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchApiClient=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const ROUTE="/v1/research-requests";
 const SAFE_CODES=new Set(["unauthorized","forbidden","rate_limited","service_unavailable","request_rejected"]);
 const ERRORS=Object.freeze({
  api_not_approved:"The API contract has not been approved.",
  submission_not_approved:"Submission is not enabled for this operation.",
  invalid_configuration:"The API integration configuration is incomplete or invalid.",
  authentication_unavailable:"A short-lived access token could not be obtained.",
  transport_unavailable:"The API transport is unavailable.",
  transport_failed:"The API request could not be completed.",
  invalid_response:"The API returned an invalid response.",
  unauthorized:"Authentication is required.",
  forbidden:"The authenticated identity is not authorized.",
  rate_limited:"The API rate limit was reached.",
  service_unavailable:"The API service is unavailable.",
  request_rejected:"The API rejected the request."
 });
 function failure(code){return Object.freeze({ok:false,code,message:ERRORS[code]||ERRORS.request_rejected});}
 function normalizeBaseUrl(value){
  if(typeof value!=="string"||!value.trim())return null;
  try{
   const url=new URL(value);
   if(url.protocol!=="https:"||url.username||url.password||url.search||url.hash)return null;
   return url.origin+url.pathname.replace(/\/+$/,"");
  }catch(_){return null;}
 }
 function createApiClient(options){
  options=options||{};
  const approved=options.apiContractApproved===true;
  const baseUrl=normalizeBaseUrl(options.baseUrl);
  const getAccessToken=options.getAccessToken;
  const transport=options.transport;
  const serialize=options.serializeRequest;
  const validateResponse=options.validateResponse;
  const configured=approved&&Boolean(baseUrl)&&typeof getAccessToken==="function"&&typeof transport==="function"&&typeof serialize==="function"&&typeof validateResponse==="function";
  function status(){
   if(!approved)return Object.freeze({available:false,code:"api_not_approved"});
   if(!configured)return Object.freeze({available:false,code:"invalid_configuration"});
   return Object.freeze({available:true,code:"ready_for_explicit_submission"});
  }
  async function submit(request,options){
   options=options||{};
   if(!approved)return failure("api_not_approved");
   if(options.submissionApproved!==true||request?.submission_enabled!==true)return failure("submission_not_approved");
   if(!configured)return failure("invalid_configuration");
   const serialized=serialize(request);
   if(!serialized||serialized.ok!==true||typeof serialized.json!=="string")return failure("request_rejected");
   let token;
   try{token=await getAccessToken();}
   catch(_){return failure("authentication_unavailable");}
   if(typeof token!=="string"||!token.trim()||!/^[A-Za-z0-9._~+\/-]+=*$/.test(token))return failure("authentication_unavailable");
   let response;
   try{
    response=await transport({
     url:baseUrl+ROUTE,
     method:"POST",
     headers:Object.freeze({"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json"}),
     body:serialized.json
    });
   }catch(_){return failure("transport_failed");}
   if(!response||!Number.isInteger(response.status))return failure("invalid_response");
   if(response.status===401)return failure("unauthorized");
   if(response.status===403)return failure("forbidden");
   if(response.status===429)return failure("rate_limited");
   if(response.status>=500)return failure("service_unavailable");
   if(response.status<200||response.status>=300){
    const code=SAFE_CODES.has(response.code)?response.code:"request_rejected";
    return failure(code);
   }
   let validation;
   try{validation=validateResponse(response.body);}
   catch(_){return failure("invalid_response");}
   if(!validation||validation.valid!==true)return failure("invalid_response");
   return Object.freeze({ok:true,status:"accepted",data:validation.value});
  }
  return Object.freeze({status,submit});
 }
 return Object.freeze({ROUTE,createApiClient,normalizeBaseUrl});
});
