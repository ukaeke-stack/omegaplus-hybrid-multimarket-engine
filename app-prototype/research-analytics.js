/* OMEGAPLUS research analytics core.
 * Pure calculations over verified, provenance-bearing observations only.
 * No network access, third-party predictions, or synthetic fallback data.
 */
(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchAnalytics=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const isObject=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const nonEmpty=v=>typeof v==="string"&&v.trim().length>0;
 const validDate=v=>typeof v==="string"&&Number.isFinite(Date.parse(v));
 const clone=v=>JSON.parse(JSON.stringify(v));
 function validateMatch(record){
  const errors=[];
  if(!isObject(record))return {valid:false,errors:["record_must_be_object"]};
  for(const key of ["fixture_id","kickoff_utc","competition","home_team","away_team","source_id","retrieved_at"])
   if(!nonEmpty(record[key]))errors.push("missing_"+key);
  for(const key of ["home_goals","away_goals"])
   if(!Number.isInteger(record[key])||record[key]<0)errors.push("invalid_"+key);
  if(!validDate(record.kickoff_utc))errors.push("invalid_kickoff_utc");
  if(!validDate(record.retrieved_at))errors.push("invalid_retrieved_at");
  if(record.verified!==true)errors.push("match_not_verified");
  if(record.status!=="completed")errors.push("match_not_completed");
  if(nonEmpty(record.home_team)&&nonEmpty(record.away_team)&&record.home_team.trim().toLowerCase()===record.away_team.trim().toLowerCase())errors.push("teams_must_differ");
  return {valid:errors.length===0,errors};
 }
 function eligibleMatches(records,{team,cutoff}={}){
  if(!Array.isArray(records))throw new TypeError("Match records must be an array.");
  if(!nonEmpty(team))throw new TypeError("A team name is required.");
  if(cutoff!==undefined&&!validDate(cutoff))throw new TypeError("Cutoff must be an ISO date-time.");
  const rejected=[];
  const eligible=[];
  records.forEach((record,index)=>{
   const check=validateMatch(record);
   if(!check.valid){rejected.push({index,fixture_id:record&&record.fixture_id||null,errors:check.errors});return;}
   const kickoff=Date.parse(record.kickoff_utc),retrieved=Date.parse(record.retrieved_at);
   if(cutoff&&(kickoff>=Date.parse(cutoff)||retrieved>Date.parse(cutoff))){rejected.push({index,fixture_id:record.fixture_id,errors:["after_cutoff"]});return;}
   if(record.home_team.toLowerCase()!==team.toLowerCase()&&record.away_team.toLowerCase()!==team.toLowerCase())return;
   eligible.push(record);
  });
  eligible.sort((a,b)=>Date.parse(b.kickoff_utc)-Date.parse(a.kickoff_utc));
  return {eligible,rejected};
 }
 function summarizeTeam(records,team,options={}){
  const {eligible,rejected}=eligibleMatches(records,{team,cutoff:options.cutoff});
  const summary={team,matches:eligible.length,wins:0,draws:0,losses:0,goals_for:0,goals_against:0,clean_sheets:0,btts:0,over_2_5:0,points:0,home:{matches:0,wins:0,draws:0,losses:0,goals_for:0,goals_against:0},away:{matches:0,wins:0,draws:0,losses:0,goals_for:0,goals_against:0},source_fixture_ids:eligible.map(x=>x.fixture_id),rejected_count:rejected.length};
  eligible.forEach(m=>{
   const home=m.home_team.toLowerCase()===team.toLowerCase(),gf=home?m.home_goals:m.away_goals,ga=home?m.away_goals:m.home_goals;
   const side=home?summary.home:summary.away;
   side.matches++;side.goals_for+=gf;side.goals_against+=ga;
   summary.goals_for+=gf;summary.goals_against+=ga;
   if(gf>ga){summary.wins++;summary.points+=3;side.wins++;}
   else if(gf===ga){summary.draws++;summary.points++;side.draws++;}
   else{summary.losses++;side.losses++;}
   if(ga===0)summary.clean_sheets++;
   if(m.home_goals>0&&m.away_goals>0)summary.btts++;
   if(m.home_goals+m.away_goals>=3)summary.over_2_5++;
  });
  const n=summary.matches;
  summary.goal_difference=summary.goals_for-summary.goals_against;
  summary.points_per_match=n?summary.points/n:null;
  summary.goals_for_per_match=n?summary.goals_for/n:null;
  summary.goals_against_per_match=n?summary.goals_against/n:null;
  summary.btts_rate=n?summary.btts/n:null;
  summary.over_2_5_rate=n?summary.over_2_5/n:null;
  return summary;
 }
 function wilsonInterval(successes,total,z=1.959963984540054){
  if(!Number.isInteger(successes)||!Number.isInteger(total)||total<0||successes<0||successes>total)throw new RangeError("Invalid binomial counts.");
  if(total===0)return null;
  const p=successes/total,z2=z*z,den=1+z2/total,center=(p+z2/(2*total))/den;
  const margin=z*Math.sqrt((p*(1-p)+z2/(4*total))/total)/den;
  return {lower:Math.max(0,center-margin),upper:Math.min(1,center+margin),confidence_level:0.95};
 }
 function summarizePlayerHitRate(observations,{player_id,metric,threshold,cutoff}={}){
  if(!Array.isArray(observations))throw new TypeError("Player observations must be an array.");
  if(!nonEmpty(player_id)||!nonEmpty(metric)||!Number.isFinite(threshold))throw new TypeError("Player, metric and numeric threshold are required.");
  if(cutoff!==undefined&&!validDate(cutoff))throw new TypeError("Cutoff must be an ISO date-time.");
  const accepted=[],rejected=[];
  observations.forEach((o,index)=>{
   const errors=[];
   if(!isObject(o))errors.push("record_must_be_object");
   else{
    for(const key of ["fixture_id","player_id","metric","source_id","observed_at"])if(!nonEmpty(o[key]))errors.push("missing_"+key);
    if(!Number.isFinite(o.value)||o.value<0)errors.push("invalid_value");
    if(!validDate(o.observed_at))errors.push("invalid_observed_at");
    if(o.verified!==true)errors.push("observation_not_verified");
   }
   if(errors.length){rejected.push({index,errors});return;}
   if(o.player_id!==player_id||o.metric!==metric)return;
   if(cutoff&&Date.parse(o.observed_at)>Date.parse(cutoff)){rejected.push({index,errors:["after_cutoff"]});return;}
   accepted.push(o);
  });
  const hits=accepted.filter(o=>o.value>=threshold).length,n=accepted.length;
  return {player_id,metric,threshold,sample_size:n,hits,hit_rate:n?hits/n:null,confidence_interval:wilsonInterval(hits,n),fixture_ids:accepted.map(o=>o.fixture_id),rejected_count:rejected.length};
 }
 function compareTeams(records,teamA,teamB,options={}){
  if(teamA.toLowerCase()===teamB.toLowerCase())throw new TypeError("Choose two different teams.");
  return {team_a:summarizeTeam(records,teamA,options),team_b:summarizeTeam(records,teamB,options),cutoff:options.cutoff||null};
 }
 return Object.freeze({validateMatch,summarizeTeam,summarizePlayerHitRate,wilsonInterval,compareTeams});
});
