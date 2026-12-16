/* Canonical Match Centre fixture contract and read-only catalogue.
 * No network adapter or fallback fixtures are bundled. All records require provenance.
 */
(function(root,factory){
  const api=factory();
  if(typeof module==="object"&&module.exports)module.exports=api;
  if(root)root.OmegaMatchCentreData=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
  "use strict";
  const STATUSES=new Set(["scheduled","live","completed","postponed","cancelled","abandoned"]);
  const object=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
  const text=v=>typeof v==="string"&&v.trim().length>0;
  const timestamp=v=>text(v)&&/(Z|[+-]\\d{2}:\\d{2})$/.test(v)&&Number.isFinite(Date.parse(v));
  const identity=f=>[f.competition.id,f.kickoff_utc,f.home_team.id,f.away_team.id].join("|");
  function validateFixture(f,{now=Date.now(),maxAgeMs=21600000}={}){
    const errors=[];
    if(!object(f))return {valid:false,errors:["record_must_be_object"]};
    for(const key of ["fixture_id","kickoff_utc","status"])if(!text(f[key]))errors.push("missing_"+key);
    if(!timestamp(f.kickoff_utc))errors.push("invalid_kickoff_utc");
    if(!STATUSES.has(f.status))errors.push("invalid_status");
    if(!object(f.competition)||!text(f.competition.id)||!text(f.competition.name))errors.push("invalid_competition");
    if(!object(f.home_team)||!text(f.home_team.id)||!text(f.home_team.name))errors.push("invalid_home_team");
    if(!object(f.away_team)||!text(f.away_team.id)||!text(f.away_team.name))errors.push("invalid_away_team");
    if(object(f.home_team)&&object(f.away_team)&&text(f.home_team.id)&&text(f.away_team.id)&&f.home_team.id===f.away_team.id)errors.push("teams_must_differ");
    if(!text(f.season))errors.push("missing_season");
    if(!object(f.source))errors.push("missing_source");
    else{
      for(const key of ["provider","record_id","fingerprint"])if(!text(f.source[key]))errors.push("missing_source_"+key);
      if(!timestamp(f.source.retrieved_at_utc))errors.push("invalid_source_retrieved_at");
    }
    if(typeof f.verified!=="boolean")errors.push("verification_flag_required");
    if(f.status==="completed"){
      for(const key of ["home_goals","away_goals"])if(!Number.isInteger(f[key])||f[key]<0)errors.push("invalid_"+key);
    }else if(f.home_goals!==undefined||f.away_goals!==undefined){
      for(const key of ["home_goals","away_goals"])if(f[key]!==undefined&&(!Number.isInteger(f[key])||f[key]<0))errors.push("invalid_"+key);
    }
    if(errors.length)return {valid:false,errors};
    const retrieved=Date.parse(f.source.retrieved_at_utc),age=now-retrieved;
    if(age<0)return {valid:false,errors:["source_timestamp_in_future"]};
    if(age>maxAgeMs)return {valid:true,errors:["source_data_stale"],freshness:"stale"};
    return {valid:true,errors:[],freshness:"fresh"};
  }
  function validateCatalogue(records,options={}){
    if(!Array.isArray(records))throw new TypeError("Fixture catalogue must be an array.");
    const idCounts=new Map(),identityCounts=new Map();
    records.forEach(f=>{
      if(object(f)&&text(f.fixture_id))idCounts.set(f.fixture_id,(idCounts.get(f.fixture_id)||0)+1);
      if(object(f)&&object(f.competition)&&object(f.home_team)&&object(f.away_team)&&text(f.kickoff_utc)&&text(f.competition.id)&&text(f.home_team.id)&&text(f.away_team.id)){
        const key=identity(f);identityCounts.set(key,(identityCounts.get(key)||0)+1);
      }
    });
    return records.map((fixture,index)=>{
      const result=validateFixture(fixture,options),errors=[...result.errors];
      if(object(fixture)&&((idCounts.get(fixture.fixture_id)||0)>1))errors.push("duplicate_fixture_id");
      if(object(fixture)&&object(fixture.competition)&&object(fixture.home_team)&&object(fixture.away_team)&&text(fixture.kickoff_utc)&&((identityCounts.get(identity(fixture))||0)>1))errors.push("conflicting_fixture_identity");
      return {index,fixture,valid:result.valid&&errors.length===0,freshness:result.freshness||"unknown",verified:fixture&&fixture.verified===true,errors};
    });
  }
  function filterFixtures(records,{date,status="all",query="",competitionId="",country="",now=Date.now(),maxAgeMs=21600000}={}){
    const q=String(query||"").trim().toLocaleLowerCase();
    return validateCatalogue(records,{now,maxAgeMs})
      .filter(row=>row.valid&&row.freshness==="fresh")
      .filter(row=>{
        const f=row.fixture, localDate=formatDateWAT(f.kickoff_utc);
        if(date&&localDate!==date)return false;
        if(status!=="all"&&f.status!==status)return false;
        if(competitionId&&f.competition.id!==competitionId)return false;
        if(country&&String(f.competition.country||"").toLowerCase()!==country.toLowerCase())return false;
        const hay=[f.home_team.name,f.away_team.name,f.competition.name,f.competition.country||""].join(" ").toLocaleLowerCase();
        return !q||hay.includes(q);
      })
      .sort((a,b)=>Date.parse(a.fixture.kickoff_utc)-Date.parse(b.fixture.kickoff_utc));
  }
  function formatDateWAT(value){
    if(!timestamp(value))return null;
    const parts=new Intl.DateTimeFormat("en-CA",{timeZone:"Africa/Lagos",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(value));
    const get=k=>parts.find(p=>p.type===k).value;
    return get("year")+"-"+get("month")+"-"+get("day");
  }
  function formatKickoffWAT(value){
    if(!timestamp(value))return null;
    return new Intl.DateTimeFormat("en-GB",{timeZone:"Africa/Lagos",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format(new Date(value));
  }
  function summarize(records,options={}){
    const rows=validateCatalogue(records,options),summary={total:rows.length,valid_fresh:0,verified:0,unverified:0,stale:0,invalid:0,by_status:{}};
    rows.forEach(row=>{
      if(!row.valid)summary.invalid++;
      else if(row.freshness==="stale")summary.stale++;
      else if(row.freshness==="fresh"){summary.valid_fresh++;if(row.verified)summary.verified++;else summary.unverified++;}
      const status=row.fixture&&row.fixture.status;
      if(status)summary.by_status[status]=(summary.by_status[status]||0)+1;
    });
    return summary;
  }
  return Object.freeze({validateFixture,validateCatalogue,filterFixtures,formatDateWAT,formatKickoffWAT,summarize});
});
