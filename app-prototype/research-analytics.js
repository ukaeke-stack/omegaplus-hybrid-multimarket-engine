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

 function summarizeRefereeEvents(events,{referee_id,cutoff}={}){
  if(!Array.isArray(events))throw new TypeError("Referee event records must be an array.");
  if(!nonEmpty(referee_id))throw new TypeError("A referee ID is required.");
  if(cutoff!==undefined&&!validDate(cutoff))throw new TypeError("Cutoff must be an ISO date-time.");
  const accepted=[],rejected=[];
  events.forEach((e,index)=>{
   const errors=[];
   if(!isObject(e))errors.push("record_must_be_object");
   else{
    for(const key of ["fixture_id","referee_id","event_type","source_id","observed_at"])if(!nonEmpty(e[key]))errors.push("missing_"+key);
    if(!validDate(e.observed_at))errors.push("invalid_observed_at");
    if(e.verified!==true)errors.push("event_not_verified");
    if(!["yellow_card","red_card","foul","penalty_awarded"].includes(e.event_type))errors.push("unsupported_event_type");
    if(e.minute!==undefined&&(!Number.isInteger(e.minute)||e.minute<0||e.minute>130))errors.push("invalid_minute");
   }
   if(errors.length){rejected.push({index,errors});return;}
   if(e.referee_id!==referee_id)return;
   if(cutoff&&Date.parse(e.observed_at)>Date.parse(cutoff)){rejected.push({index,errors:["after_cutoff"]});return;}
   accepted.push(e);
  });
  const fixtures=[...new Set(accepted.map(e=>e.fixture_id))];
  const counts={yellow_cards:0,red_cards:0,fouls:0,penalties_awarded:0};
  accepted.forEach(e=>{
   if(e.event_type==="yellow_card")counts.yellow_cards++;
   if(e.event_type==="red_card")counts.red_cards++;
   if(e.event_type==="foul")counts.fouls++;
   if(e.event_type==="penalty_awarded")counts.penalties_awarded++;
  });
  const n=fixtures.length;
  return {referee_id,fixtures:n,events:accepted.length,...counts,yellow_cards_per_match:n?counts.yellow_cards/n:null,red_cards_per_match:n?counts.red_cards/n:null,fouls_per_match:n?counts.fouls/n:null,penalties_per_match:n?counts.penalties_awarded/n:null,source_fixture_ids:fixtures,rejected_count:rejected.length};
 }

 function poisson(lambda,maxGoals=10){
  if(!Number.isFinite(lambda)||lambda<0)throw new RangeError("Expected goals must be a non-negative finite number.");
  const values=[Math.exp(-lambda)];
  for(let k=1;k<=maxGoals;k++)values[k]=values[k-1]*lambda/k;
  return values;
 }
 function simulateMatch(records,homeTeam,awayTeam,{cutoff,minSample=3,maxGoals=10}={}){
  if(!nonEmpty(homeTeam)||!nonEmpty(awayTeam)||homeTeam.toLowerCase()===awayTeam.toLowerCase())throw new TypeError("Choose two different team names.");
  if(!Number.isInteger(minSample)||minSample<1||!Number.isInteger(maxGoals)||maxGoals<5||maxGoals>15)throw new RangeError("Invalid simulator settings.");
  const home=eligibleMatches(records,{team:homeTeam,cutoff}).eligible.filter(m=>m.home_team.toLowerCase()===homeTeam.toLowerCase());
  const away=eligibleMatches(records,{team:awayTeam,cutoff}).eligible.filter(m=>m.away_team.toLowerCase()===awayTeam.toLowerCase());
  const rejected=eligibleMatches(records,{team:homeTeam,cutoff}).rejected.length+eligibleMatches(records,{team:awayTeam,cutoff}).rejected.length;
  if(home.length<minSample||away.length<minSample)return {available:false,reason:"insufficient_home_away_sample",required_per_team:minSample,home_sample:home.length,away_sample:away.length,rejected_count:rejected,interpretation:"No simulation produced. More verified home and away results are required."};
  const mean=(rows,fn)=>rows.reduce((sum,row)=>sum+fn(row),0)/rows.length;
  const homeFor=mean(home,m=>m.home_goals),homeAgainst=mean(home,m=>m.away_goals);
  const awayFor=mean(away,m=>m.away_goals),awayAgainst=mean(away,m=>m.home_goals);
  const lambdaHome=(homeFor+awayAgainst)/2,lambdaAway=(awayFor+homeAgainst)/2;
  const hp=poisson(lambdaHome,maxGoals),ap=poisson(lambdaAway,maxGoals);
  let homeWin=0,draw=0,awayWin=0,over25=0,btts=0,total=0,best={score:null,probability:0};
  for(let h=0;h<=maxGoals;h++)for(let a=0;a<=maxGoals;a++){
   const p=hp[h]*ap[a];total+=p;
   if(h>a)homeWin+=p;else if(h===a)draw+=p;else awayWin+=p;
   if(h+a>=3)over25+=p;if(h>0&&a>0)btts+=p;
   if(p>best.probability)best={score:h+"-"+a,probability:p};
  }
  const normalize=v=>v/total;
  return {available:true,classification:"exploratory_poisson_baseline_not_production_forecast",home_team:homeTeam,away_team:awayTeam,expected_goals:{home:Number(lambdaHome.toFixed(4)),away:Number(lambdaAway.toFixed(4))},probabilities:{home_win:normalize(homeWin),draw:normalize(draw),away_win:normalize(awayWin),over_2_5:normalize(over25),both_teams_to_score:normalize(btts)},most_likely_score_grid_cell:best,home_sample:home.length,away_sample:away.length,source_fixture_ids:{home:home.map(m=>m.fixture_id),away:away.map(m=>m.fixture_id)},rejected_count:rejected,cutoff:cutoff||null,model_notes:"Independent Poisson goal counts; expected goals are simple averages of verified home attack/away defence and away attack/home defence. No lineup, injury, strength adjustment, calibration or market data is included. Grid is truncated at "+maxGoals+" goals and normalized within that grid."};
 }

 function compareFormEdge(forecast,prices,{expectedSelections,cutoff,maxPriceAgeMinutes=60}={}){
  const errors=[];
  if(!isObject(forecast))throw new TypeError("An OMEGAPLUS forecast object is required.");
  for(const key of ["forecast_id","fixture_id","market_key","selection","model_id","model_version","input_snapshot_id","generated_at"])if(!nonEmpty(forecast[key]))errors.push("missing_forecast_"+key);
  if(forecast.producer!=="OMEGAPLUS")errors.push("forecast_not_from_omegaplus");
  if(!Number.isFinite(forecast.probability)||forecast.probability<=0||forecast.probability>=1)errors.push("invalid_forecast_probability");
  if(!validDate(forecast.generated_at))errors.push("invalid_forecast_timestamp");
  if(!Array.isArray(prices)||!prices.length)throw new TypeError("Verified bookmaker price records are required.");
  if(!Array.isArray(expectedSelections)||expectedSelections.length<2||expectedSelections.some(x=>!nonEmpty(x))||new Set(expectedSelections).size!==expectedSelections.length)throw new TypeError("Provide the complete, unique mutually exclusive outcome list for this market.");
  if(!Number.isFinite(maxPriceAgeMinutes)||maxPriceAgeMinutes<=0)throw new RangeError("Maximum price age must be positive.");
  if(cutoff!==undefined&&!validDate(cutoff))throw new TypeError("Cutoff must be an ISO date-time.");
  if(cutoff&&validDate(forecast.generated_at)&&Date.parse(forecast.generated_at)>Date.parse(cutoff))errors.push("forecast_after_cutoff");
  if(errors.length)return {available:false,reason:"invalid_forecast_contract",errors};
  const rows=[],rejected=[];
  prices.forEach((p,index)=>{
   const e=[];
   if(!isObject(p))e.push("record_must_be_object");
   else{
    for(const key of ["fixture_id","market_key","selection","bookmaker","source_id","captured_at"])if(!nonEmpty(p[key]))e.push("missing_"+key);
    if(!Number.isFinite(p.decimal_odds)||p.decimal_odds<=1)e.push("invalid_decimal_odds");
    if(!validDate(p.captured_at))e.push("invalid_price_timestamp");
    if(p.verified!==true)e.push("price_not_verified");
   }
   if(e.length){rejected.push({index,errors:e});return;}
   if(p.fixture_id!==forecast.fixture_id||p.market_key!==forecast.market_key)return;
   if(cutoff&&Date.parse(p.captured_at)>Date.parse(cutoff)){rejected.push({index,errors:["price_after_cutoff"]});return;}
   rows.push(p);
  });
  const matches=rows.filter(p=>p.selection===forecast.selection);
  if(!matches.length)return {available:false,reason:"no_matching_verified_price",rejected_count:rejected.length};
  const bookmaker=matches[0].bookmaker,captured=matches[0].captured_at;
  const book=rows.filter(p=>p.bookmaker===bookmaker&&p.captured_at===captured);
  const bySelection=new Map();
  book.forEach(p=>{if(bySelection.has(p.selection))bySelection.set(p.selection,null);else bySelection.set(p.selection,p);});
  const missing=expectedSelections.filter(s=>!bySelection.get(s));
  if(missing.length)return {available:false,reason:"incomplete_or_ambiguous_price_book",bookmaker,missing_selections:missing,rejected_count:rejected.length};
  const selected=bySelection.get(forecast.selection);
  if(!selected)return {available:false,reason:"forecast_selection_not_in_price_book",bookmaker,rejected_count:rejected.length};
  const implied=expectedSelections.reduce((sum,s)=>sum+1/bySelection.get(s).decimal_odds,0);
  const rawImplied=1/selected.decimal_odds,fairMarket=rawImplied/implied;
  const ageMinutes=(Date.parse(forecast.generated_at)-Date.parse(captured))/60000;
  if(ageMinutes<0)return {available:false,reason:"price_captured_after_forecast",bookmaker,rejected_count:rejected.length};
  if(ageMinutes>maxPriceAgeMinutes)return {available:false,reason:"stale_market_price",age_minutes:ageMinutes,max_age_minutes:maxPriceAgeMinutes,bookmaker,rejected_count:rejected.length};
  const edge=forecast.probability-fairMarket,ev=forecast.probability*selected.decimal_odds-1;
  return {available:true,classification:"research_comparison_not_betting_advice",forecast_id:forecast.forecast_id,fixture_id:forecast.fixture_id,market_key:forecast.market_key,selection:forecast.selection,model_id:forecast.model_id,model_version:forecast.model_version,bookmaker,price_source_id:selected.source_id,price_captured_at:captured,forecast_generated_at:forecast.generated_at,decimal_odds:selected.decimal_odds,model_probability:forecast.probability,raw_implied_probability:rawImplied,market_overround:implied-1,normalized_market_probability:fairMarket,probability_edge:edge,expected_value_per_unit_stake:ev,price_age_minutes:ageMinutes,complete_outcomes:expectedSelections,rejected_count:rejected.length,notes:"Market probability is normalized across the supplied complete mutually exclusive outcome set to remove the bookmaker overround. Expected value uses the quoted decimal price and OMEGAPLUS probability; it is not a guarantee and depends on forecast calibration. Prices must be contemporaneous and independently verified."};
 }
\n function compareTeams(records,teamA,teamB,options={}){
  if(teamA.toLowerCase()===teamB.toLowerCase())throw new TypeError("Choose two different teams.");
  return {team_a:summarizeTeam(records,teamA,options),team_b:summarizeTeam(records,teamB,options),cutoff:options.cutoff||null};
 }
 return Object.freeze({validateMatch,summarizeTeam,summarizePlayerHitRate,summarizeRefereeEvents,wilsonInterval,compareTeams,simulateMatch,compareFormEdge});
});
