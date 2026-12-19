(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchApiClient=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const CREATE_PATH="/v1/research-requests";
 const CONTENT_TYPE="application/json; charset=utf-8";
 const SAFE_ERROR_CODES=new Set(["unauthorized","forbidden","invalid_request","unsupported_market","rate_limited","conflict","service_unavailable","request_failed"]);
 function createResearchApiClient(options){
  const config=options||{};
  const baseUrl=config.baseUrl;
  const transport=config.transport;
  const tokenProvider=config.tokenProvider;
  const validateResponse=config.validateResponse;
  if(typeof baseUrl!=="string"||!baseUrl.trim())throw new Error("An approved API base URL is required.");
  let parsed;
  try{parsed=new URL(baseUrl);}catch(_){throw new Error("The API base URL is invalid.");}
  if(parsed.protocol!=="https:")throw new Error("The API base URL must use HTTPS.");
  if(parsed.username||parsed.password||parsed.search||parsed.hash)throw new Error("The API base URL must not contain credentials, query parameters or fragments.");
  if(typeof transport!=="function")throw new Error("An explicit transport adapter is required; no default network transport is provided.");
  if(typeof tokenProvider!=="function")throw new Error("An in-memory access-token provider is required.");
  if(typeof validateResponse!=="function")throw new Error("An explicit research-job response validator is required.");
  const origin=parsed.origin,basePath=parsed.pathname.replace(/\/$/,"");
  async function send(path,body){
   let token;
   try{token=await tokenProvider();}catch(_){return {ok:false,status:"authentication_unavailable",error:{code:"authentication_unavailable",message:"An access token could not be obtained."}};}
   if(typeof token!=="string"||!token.trim())return {ok:false,status:"unauthenticated",error:{code:"unauthenticated",message:"Sign in is required before an API request can be made."}};
   if(!/^[A-Za-z0-9._~+\/-]+=*$/.test(token))return {ok:false,status:"authentication_unavailable",error:{code:"authentication_unavailable",message:"The access token format is invalid."}};
   let response;
   try{
    response=await transport({
     url:origin+basePath+path,
     method:"POST",
     headers:{Accept:"application/json","Content-Type":CONTENT_TYPE,Authorization:"Bearer "+token},
     body:JSON.stringify(body)
    });
   }catch(_){return {ok:false,status:"network_error",error:{code:"network_error",message:"The API transport failed. Sensitive request details were not exposed."}};}
   if(!response||!Number.isInteger(response.status))return {ok:false,status:"invalid_transport_response",error:{code:"invalid_transport_response",message:"The API transport returned an invalid response envelope."}};
   if(response.status<200||response.status>=300){
    const code=SAFE_ERROR_CODES.has(response.error?.code)?response.error.code:"request_failed";
    const messages={unauthorized:"Authentication is required.",forbidden:"The request is not permitted.",invalid_request:"The API rejected the request format.",unsupported_market:"The requested market is not supported.",rate_limited:"The API rate limit was reached.",conflict:"The request conflicts with current server state.",service_unavailable:"The API service is temporarily unavailable.",request_failed:"The API rejected the request."};
    return {ok:false,status:"http_error",httpStatus:response.status,error:{code,message:messages[code]}};
   }
   let validation;
   try{validation=validateResponse(response.data);}catch(_){return {ok:false,status:"invalid_api_response",error:{code:"invalid_api_response",message:"The API response could not be validated."}};}
   if(!validation||validation.valid!==true)return {ok:false,status:"invalid_api_response",error:{code:"invalid_api_response",message:"The API response did not match the approved research-job contract."}};
   return {ok:true,status:"accepted",data:response.data};
  }
  return Object.freeze({
   createResearchRequest(request){
    if(!request||typeof request!=="object"||Array.isArray(request))return Promise.resolve({ok:false,status:"invalid_request",error:{code:"invalid_request",message:"A research request object is required."}});
    if(request.submission_enabled!==true)return Promise.resolve({ok:false,status:"submission_not_authorized",error:{code:"submission_not_authorized",message:"The current prototype research export is not approved for API submission."}});
    return send(CREATE_PATH,request);
   }
  });
 }
 return Object.freeze({CREATE_PATH,createResearchApiClient});
});
