(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaFixtureContract=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const STATUSES=new Set(["scheduled","live","completed","postponed","cancelled","abandoned"]);
 function validateFixtureRecord(f,{now=Date.now(),maxAgeMs=21600000}={}){
  const issues=[];
  const required=["id","home","away","competition","country","date","kickoff","time_zone","status","source_id","source_name"];
  for(const key of required)if(typeof f?.[key]!=="string"||!f[key].trim())issues.push("required_"+key);
  if(typeof f?.home==="string"&&typeof f?.away==="string"&&f.home.trim().toLowerCase()===f.away.trim().toLowerCase())issues.push("teams_must_differ");
  if(typeof f?.date==="string"){
   if(!/^\d{4}-\d{2}-\d{2}$/.test(f.date))issues.push("invalid_kickoff_date");
   else{const d=new Date(f.date+"T00:00:00Z");if(Number.isNaN(d.getTime())||d.toISOString().slice(0,10)!==f.date)issues.push("invalid_kickoff_date");}
  }
  if(typeof f?.kickoff==="string"&&!/^([01]\d|2[0-3]):[0-5]\d$/.test(f.kickoff))issues.push("invalid_kickoff_time");
  if(typeof f?.time_zone==="string"){try{new Intl.DateTimeFormat("en",{timeZone:f.time_zone});}catch(_){issues.push("invalid_time_zone");}}
  if(!STATUSES.has(f?.status))issues.push("invalid_fixture_status");
  if(typeof f?.verified!=="boolean")issues.push("verification_flag_required");
  if(typeof f?.live!=="boolean")issues.push("live_flag_required");
  if(f?.as_of!==null&&f?.as_of!==undefined&&(typeof f.as_of!=="string"||Number.isNaN(Date.parse(f.as_of))))issues.push("invalid_source_timestamp");
  if(issues.length)return {status:"invalid",issues};
  if(!f.as_of)return {status:"freshness_unknown",issues:["source_timestamp_missing"]};
  const age=now-Date.parse(f.as_of);
  if(age<0)return {status:"invalid",issues:["source_timestamp_in_future"]};
  if(age>maxAgeMs)return {status:"stale",issues:["source_data_stale"]};
  return {status:f.verified?"valid_verified":"valid_unverified",issues:[]};
 }
 function validateFixtureCatalogue(records,options={}){
  const seen=new Set(),duplicates=new Set();
  records.forEach(f=>{if(seen.has(f.id))duplicates.add(f.id);seen.add(f.id);});
  return records.map(f=>{const result=validateFixtureRecord(f,options);return duplicates.has(f.id)?{fixture:f,status:"invalid",issues:[...result.issues,"duplicate_fixture_id"]}:{fixture:f,...result};});
 }
 function assessForecastReadiness(records,selectedIds,marketAssignments,providerAvailable,options={}){
  const validated=validateFixtureCatalogue(records,options);
  const byId=new Map(validated.map(r=>[r.fixture.id,r]));
  const fixtures=selectedIds.map(id=>byId.get(id)).filter(Boolean);
  const blockers=[];
  if(!selectedIds.length)blockers.push("empty_fixture_selection");
  if(fixtures.length!==selectedIds.length)blockers.push("unknown_fixture_id");
  fixtures.forEach(r=>{if(r.status!=="valid_verified")blockers.push("fixture_"+r.fixture.id+"_"+r.status);});
  selectedIds.forEach(id=>{if(!marketAssignments[id])blockers.push("market_missing_"+id);});
  if(!providerAvailable)blockers.push("forecast_provider_unavailable");
  return {ready:blockers.length===0,blockers,fixtures};
 }
 return Object.freeze({validateFixtureRecord,validateFixtureCatalogue,assessForecastReadiness});
});
