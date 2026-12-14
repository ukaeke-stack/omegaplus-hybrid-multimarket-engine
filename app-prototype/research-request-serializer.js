(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchSerializer=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const CONTENT_TYPE="application/json; charset=utf-8";
 const MESSAGES=Object.freeze({
  unsupported_schema_version:"The request schema version is not supported.",
  unsupported_record_type:"The research record type is not supported.",
  invalid_created_at:"The creation timestamp is invalid.",
  unsupported_source:"The request source is not supported.",
  submission_must_remain_disabled:"Research exports cannot be submitted.",
  fixtures_must_be_non_empty_array:"At least one fixture is required.",
  unsupported_market_key:"The selected market is not supported.",
  duplicate_fixture_id:"Fixture identifiers must be unique.",
  invalid_kickoff_date:"The fixture date is invalid.",
  invalid_kickoff_time:"The kickoff time is invalid.",
  invalid_time_zone:"The timezone is invalid."
 });
 function normalizeErrors(errors){
  return errors.map(raw=>{
   const parts=String(raw).split(":");
   const path=parts.length>1?parts[0]:"request";
   const code=parts.length>1?parts.slice(1).join(":"):"invalid_request";
   return Object.freeze({code,path,message:MESSAGES[code]||"The research request failed contract validation ("+code+")."});
  });
 }
 function serializeResearchRequest(request,validator){
  const validate=validator||(typeof module==="object"&&module.exports?require("./research-request-contract.js").validateResearchRequest:root.OmegaResearchRequestContract.validateResearchRequest);
  const result=validate(request);
  if(!result.valid)return Object.freeze({ok:false,errors:normalizeErrors(result.errors)});
  let json,roundTrip;
  try{json=JSON.stringify(request);roundTrip=JSON.parse(json);}
  catch(_){return Object.freeze({ok:false,errors:[Object.freeze({code:"serialization_failed",path:"request",message:"The request could not be serialized as JSON."})]});}
  const second=validate(roundTrip);
  if(!second.valid)return Object.freeze({ok:false,errors:normalizeErrors(second.errors)});
  return Object.freeze({ok:true,json,contentType:CONTENT_TYPE,request:roundTrip});
 }
 function createResearchApiAdapter(validator){
  return Object.freeze({prepare(request){
   const serialized=serializeResearchRequest(request,validator);
   if(!serialized.ok)return Object.freeze({status:"rejected",submitted:false,errors:serialized.errors});
   return Object.freeze({status:"prepared_not_submitted",submitted:false,method:"POST",endpoint:null,contentType:serialized.contentType,body:serialized.json});
  }});
 }
 return Object.freeze({CONTENT_TYPE,normalizeErrors,serializeResearchRequest,createResearchApiAdapter});
});
