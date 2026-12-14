(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchRequestContract=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const SCHEMA_VERSION="omegaplus.research-set.v1";
 const RECORD_TYPE="research_only_not_betting_slip";
 const MARKET_KEYS=Object.freeze(["match_result","over_2_5","both_teams_to_score","double_chance"]);
 const CONTRACT_STATUSES=new Set(["invalid","stale","freshness_unknown","valid_unverified","valid_verified"]);
 const TOP_KEYS=["schema_version","record_type","created_at","source","submission_enabled","fixtures","validation","forecast_readiness"];
 const FIXTURE_KEYS=["fixture_id","home_team","away_team","competition","country","kickoff_date","kickoff_time","time_zone","fixture_status","market_key","data_verified","contract_status","contract_issues"];
 const VALIDATION_KEYS=["unique_fixture_count","market_assignments_complete","fixture_contract_blockers","forecast_ready","fixtures_verified","forecast_api_connected"];
 const READINESS_KEYS=["ready","blockers"];
 function isObject(value){return value!==null&&typeof value==="object"&&!Array.isArray(value);}
 function exactKeys(value,keys,path,errors){
  if(!isObject(value)){errors.push(path+":must_be_object");return false;}
  for(const key of keys)if(!Object.prototype.hasOwnProperty.call(value,key))errors.push(path+":missing_"+key);
  for(const key of Object.keys(value))if(!keys.includes(key))errors.push(path+":unsupported_property_"+key);
  return true;
 }
 function nonEmpty(value){return typeof value==="string"&&value.trim().length>0;}
 function isIsoDate(value){
  if(typeof value!=="string"||!/^\\d{4}-\\d{2}-\\d{2}$/.test(value))return false;
  const date=new Date(value+"T00:00:00.000Z");
  return !Number.isNaN(date.getTime())&&date.toISOString().slice(0,10)===value;
 }
 function isDateTime(value){
  return typeof value==="string"&&/^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d{1,3})?(?:Z|[+-]\\d{2}:\\d{2})$/.test(value)&&!Number.isNaN(Date.parse(value));
 }
 function stringArray(value){return Array.isArray(value)&&value.every(nonEmpty);}
 function validateResearchRequest(request){
  const errors=[];
  if(!exactKeys(request,TOP_KEYS,"request",errors))return {valid:false,errors};
  if(request.schema_version!==SCHEMA_VERSION)errors.push("request:unsupported_schema_version");
  if(request.record_type!==RECORD_TYPE)errors.push("request:unsupported_record_type");
  if(!isDateTime(request.created_at))errors.push("request:invalid_created_at");
  if(request.source!=="static_app_prototype_sample_data")errors.push("request:unsupported_source");
  if(request.submission_enabled!==false)errors.push("request:submission_must_remain_disabled");
  if(!Array.isArray(request.fixtures)||request.fixtures.length===0)errors.push("request:fixtures_must_be_non_empty_array");
  const fixtures=Array.isArray(request.fixtures)?request.fixtures:[];
  const ids=new Set();
  fixtures.forEach((fixture,index)=>{
   const path="fixtures["+index+"]";
   if(!exactKeys(fixture,FIXTURE_KEYS,path,errors))return;
   for(const key of ["fixture_id","home_team","away_team","competition","country","kickoff_time","time_zone","fixture_status","market_key","contract_status"])if(!nonEmpty(fixture[key]))errors.push(path+":invalid_"+key);
   if(typeof fixture.fixture_id==="string"){if(ids.has(fixture.fixture_id))errors.push(path+":duplicate_fixture_id");ids.add(fixture.fixture_id);}
   if(nonEmpty(fixture.home_team)&&nonEmpty(fixture.away_team)&&fixture.home_team.trim().toLowerCase()===fixture.away_team.trim().toLowerCase())errors.push(path+":teams_must_differ");
   if(!isIsoDate(fixture.kickoff_date))errors.push(path+":invalid_kickoff_date");
   if(typeof fixture.kickoff_time==="string"&&!/^([01]\\d|2[0-3]):[0-5]\\d$/.test(fixture.kickoff_time))errors.push(path+":invalid_kickoff_time");
   if(typeof fixture.time_zone==="string"){try{new Intl.DateTimeFormat("en",{timeZone:fixture.time_zone});}catch(_){errors.push(path+":invalid_time_zone");}}
   if(!["scheduled","live","completed","postponed","cancelled","abandoned"].includes(fixture.fixture_status))errors.push(path+":unsupported_fixture_status");
   if(!MARKET_KEYS.includes(fixture.market_key))errors.push(path+":unsupported_market_key");
   if(typeof fixture.data_verified!=="boolean")errors.push(path+":data_verified_must_be_boolean");
   if(!CONTRACT_STATUSES.has(fixture.contract_status))errors.push(path+":unsupported_contract_status");
   if(!stringArray(fixture.contract_issues))errors.push(path+":contract_issues_must_be_string_array");
  });
  if(exactKeys(request.validation,VALIDATION_KEYS,"validation",errors)){
   const v=request.validation;
   if(!Number.isInteger(v.unique_fixture_count)||v.unique_fixture_count<0)errors.push("validation:invalid_unique_fixture_count");
   if(v.unique_fixture_count!==ids.size)errors.push("validation:unique_fixture_count_mismatch");
   for(const key of ["market_assignments_complete","forecast_ready","fixtures_verified","forecast_api_connected"])if(typeof v[key]!=="boolean")errors.push("validation:"+key+"_must_be_boolean");
   if(!stringArray(v.fixture_contract_blockers))errors.push("validation:fixture_contract_blockers_must_be_string_array");
  }
  if(exactKeys(request.forecast_readiness,READINESS_KEYS,"forecast_readiness",errors)){
   if(typeof request.forecast_readiness.ready!=="boolean")errors.push("forecast_readiness:ready_must_be_boolean");
   if(!stringArray(request.forecast_readiness.blockers))errors.push("forecast_readiness:blockers_must_be_string_array");
   if(request.forecast_readiness.ready!==false)errors.push("forecast_readiness:must_remain_not_ready_in_prototype");
  }
  if(request.validation&&request.validation.forecast_ready!==request.forecast_readiness?.ready)errors.push("request:forecast_readiness_mismatch");
  if(request.validation&&request.validation.market_assignments_complete!==fixtures.every(f=>nonEmpty(f?.market_key)))errors.push("request:market_assignment_summary_mismatch");
  return {valid:errors.length===0,errors};
 }
 return Object.freeze({SCHEMA_VERSION,RECORD_TYPE,MARKET_KEYS,validateResearchRequest});
});
