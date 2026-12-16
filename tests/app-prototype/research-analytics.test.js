const test=require("node:test");
const assert=require("node:assert/strict");
const analytics=require("../../app-prototype/research-analytics");
const matches=[
 {fixture_id:"m1",kickoff_utc:"2026-10-01T18:00:00Z",retrieved_at:"2026-10-01T20:00:00Z",competition:"League A",home_team:"Alpha",away_team:"Beta",home_goals:2,away_goals:1,status:"completed",verified:true,source_id:"official-a"},
 {fixture_id:"m2",kickoff_utc:"2026-10-08T18:00:00Z",retrieved_at:"2026-10-08T20:00:00Z",competition:"League A",home_team:"Gamma",away_team:"Alpha",home_goals:0,away_goals:0,status:"completed",verified:true,source_id:"official-a"},
 {fixture_id:"m3",kickoff_utc:"2026-10-15T18:00:00Z",retrieved_at:"2026-10-15T20:00:00Z",competition:"League A",home_team:"Alpha",away_team:"Delta",home_goals:3,away_goals:2,status:"completed",verified:true,source_id:"official-a"},
 {fixture_id:"m4",kickoff_utc:"2026-10-22T18:00:00Z",retrieved_at:"2026-10-22T20:00:00Z",competition:"League A",home_team:"Alpha",away_team:"Epsilon",home_goals:1,away_goals:0,status:"completed",verified:false,source_id:"unverified"},
 {fixture_id:"m5",kickoff_utc:"2026-10-29T18:00:00Z",retrieved_at:"2026-10-29T20:00:00Z",competition:"League A",home_team:"Alpha",away_team:"Zeta",home_goals:4,away_goals:0,status:"completed",verified:true,source_id:"official-a"}
];
test("match contract requires verified completed records and provenance",()=>{
 assert.equal(analytics.validateMatch(matches[0]).valid,true);
 assert.deepEqual(analytics.validateMatch(matches[3]).errors,["match_not_verified"]);
 assert.ok(analytics.validateMatch({...matches[0],source_id:""}).errors.includes("missing_source_id"));
});
test("team summary calculates WDL, goals, points and goal-market rates from verified matches",()=>{
 const s=analytics.summarizeTeam(matches,"Alpha");
 assert.equal(s.matches,4);
 assert.deepEqual([s.wins,s.draws,s.losses,s.points],[3,1,0,10]);
 assert.deepEqual([s.goals_for,s.goals_against,s.goal_difference],[9,3,6]);
 assert.equal(s.over_2_5,3);
 assert.equal(s.btts,2);
 assert.equal(s.rejected_count,1);
});
test("team summary enforces kickoff and retrieval cutoff to prevent temporal leakage",()=>{
 const s=analytics.summarizeTeam(matches,"Alpha",{cutoff:"2026-10-20T00:00:00Z"});
 assert.equal(s.matches,3);
 assert.deepEqual(s.source_fixture_ids,["m3","m2","m1"]);
 assert.equal(s.rejected_count,2);
});
test("team comparison requires distinct teams and uses same cutoff",()=>{
 const c=analytics.compareTeams(matches,"Alpha","Beta",{cutoff:"2026-10-20T00:00:00Z"});
 assert.equal(c.team_a.matches,3);
 assert.equal(c.team_b.matches,1);
 assert.throws(()=>analytics.compareTeams(matches,"Alpha","alpha"),/different teams/);
});
test("player hit rate reports sample size and Wilson uncertainty",()=>{
 const rows=[1,2,3,4,5].map((value,i)=>({fixture_id:"p"+i,player_id:"player-1",metric:"shots",value,observed_at:"2026-11-01T12:00:00Z",source_id:"provider-x",verified:true}));
 const r=analytics.summarizePlayerHitRate(rows,{player_id:"player-1",metric:"shots",threshold:3});
 assert.deepEqual([r.sample_size,r.hits,r.hit_rate],[5,3,0.6]);
 assert.ok(r.confidence_interval.lower<r.hit_rate);
 assert.ok(r.confidence_interval.upper>r.hit_rate);
});
test("player hit rate excludes unverified and post-cutoff observations",()=>{
 const rows=[
  {fixture_id:"a",player_id:"p",metric:"shots",value:4,observed_at:"2026-11-01T12:00:00Z",source_id:"s",verified:true},
  {fixture_id:"b",player_id:"p",metric:"shots",value:4,observed_at:"2026-11-02T12:00:00Z",source_id:"s",verified:false},
  {fixture_id:"c",player_id:"p",metric:"shots",value:4,observed_at:"2026-11-03T12:00:00Z",source_id:"s",verified:true}
 ];
 const r=analytics.summarizePlayerHitRate(rows,{player_id:"p",metric:"shots",threshold:3,cutoff:"2026-11-02T00:00:00Z"});
 assert.equal(r.sample_size,1);
 assert.equal(r.hits,1);
 assert.equal(r.rejected_count,2);
});
test("zero-sample hit rate is null, not zero percent",()=>{
 const r=analytics.summarizePlayerHitRate([],{player_id:"p",metric:"shots",threshold:2});
 assert.equal(r.hit_rate,null);
 assert.equal(r.confidence_interval,null);
});

test("referee analytics counts verified card, foul and penalty events per unique fixture",()=>{
 const events=[
  {fixture_id:"r1",referee_id:"ref-1",event_type:"yellow_card",minute:12,observed_at:"2026-11-01T12:00:00Z",source_id:"official",verified:true},
  {fixture_id:"r1",referee_id:"ref-1",event_type:"foul",minute:22,observed_at:"2026-11-01T12:00:00Z",source_id:"official",verified:true},
  {fixture_id:"r2",referee_id:"ref-1",event_type:"red_card",minute:75,observed_at:"2026-11-08T12:00:00Z",source_id:"official",verified:true},
  {fixture_id:"r2",referee_id:"ref-1",event_type:"penalty_awarded",minute:80,observed_at:"2026-11-08T12:00:00Z",source_id:"official",verified:true},
  {fixture_id:"r3",referee_id:"ref-1",event_type:"yellow_card",minute:20,observed_at:"2026-11-15T12:00:00Z",source_id:"unverified",verified:false}
 ];
 const r=analytics.summarizeRefereeEvents(events,{referee_id:"ref-1"});
 assert.equal(r.fixtures,2);
 assert.equal(r.yellow_cards,1);
 assert.equal(r.red_cards,1);
 assert.equal(r.fouls,1);
 assert.equal(r.penalties_awarded,1);
 assert.equal(r.yellow_cards_per_match,0.5);
 assert.equal(r.rejected_count,1);
});
test("referee analytics enforces event vocabulary and observation cutoff",()=>{
 const events=[
  {fixture_id:"r1",referee_id:"ref-1",event_type:"yellow_card",observed_at:"2026-11-01T12:00:00Z",source_id:"s",verified:true},
  {fixture_id:"r2",referee_id:"ref-1",event_type:"goal",observed_at:"2026-11-01T12:00:00Z",source_id:"s",verified:true},
  {fixture_id:"r3",referee_id:"ref-1",event_type:"foul",observed_at:"2026-11-03T12:00:00Z",source_id:"s",verified:true}
 ];
 const r=analytics.summarizeRefereeEvents(events,{referee_id:"ref-1",cutoff:"2026-11-02T00:00:00Z"});
 assert.equal(r.fixtures,1);
 assert.equal(r.yellow_cards,1);
 assert.equal(r.rejected_count,2);
});

test("match simulator requires verified home and away samples and reports an exploratory baseline",()=>{
 const rows=[];
 for(let i=0;i<3;i++){
  rows.push({fixture_id:"h"+i,kickoff_utc:"2026-10-"+String(1+i*2).padStart(2,"0")+"T18:00:00Z",retrieved_at:"2026-10-"+String(1+i*2).padStart(2,"0")+"T20:00:00Z",competition:"League",home_team:"Alpha",away_team:"Other"+i,home_goals:2,away_goals:1,status:"completed",verified:true,source_id:"official"});
  rows.push({fixture_id:"a"+i,kickoff_utc:"2026-10-"+String(2+i*2).padStart(2,"0")+"T18:00:00Z",retrieved_at:"2026-10-"+String(2+i*2).padStart(2,"0")+"T20:00:00Z",competition:"League",home_team:"Other"+i,away_team:"Beta",home_goals:1,away_goals:2,status:"completed",verified:true,source_id:"official"});
 }
 const r=analytics.simulateMatch(rows,"Alpha","Beta");
 assert.equal(r.available,true);
 assert.equal(r.classification,"exploratory_poisson_baseline_not_production_forecast");
 assert.ok(Math.abs(r.probabilities.home_win+r.probabilities.draw+r.probabilities.away_win-1)<1e-10);
 assert.equal(analytics.simulateMatch(rows.slice(0,2),"Alpha","Beta").available,false);
});

test("Form Edges compares OMEGAPLUS probabilities with a complete verified bookmaker book",()=>{
 const forecast={producer:"OMEGAPLUS",forecast_id:"f1",fixture_id:"fx1",market_key:"match_winner",selection:"home",probability:0.55,model_id:"internal-model",model_version:"v2",input_snapshot_id:"snap1",generated_at:"2026-11-01T10:00:00Z"};
 const prices=[
  {fixture_id:"fx1",market_key:"match_winner",selection:"home",bookmaker:"book-a",decimal_odds:1.8,source_id:"price-feed",captured_at:"2026-11-01T09:55:00Z",verified:true},
  {fixture_id:"fx1",market_key:"match_winner",selection:"draw",bookmaker:"book-a",decimal_odds:3.5,source_id:"price-feed",captured_at:"2026-11-01T09:55:00Z",verified:true},
  {fixture_id:"fx1",market_key:"match_winner",selection:"away",bookmaker:"book-a",decimal_odds:4.5,source_id:"price-feed",captured_at:"2026-11-01T09:55:00Z",verified:true}
 ];
 const r=analytics.compareFormEdge(forecast,prices,{expectedSelections:["home","draw","away"]});
 assert.equal(r.available,true);
 assert.equal(r.classification,"research_comparison_not_betting_advice");
 assert.ok(r.probability_edge>0);
 assert.ok(r.market_overround>0);
 assert.ok(Number.isFinite(r.expected_value_per_unit_stake));
});
test("Form Edges rejects third-party forecasts and incomplete or stale price books",()=>{
 const forecast={producer:"external-provider",forecast_id:"f1",fixture_id:"fx1",market_key:"1x2",selection:"home",probability:0.6,model_id:"m",model_version:"1",input_snapshot_id:"s",generated_at:"2026-11-01T10:00:00Z"};
 const prices=[{fixture_id:"fx1",market_key:"1x2",selection:"home",bookmaker:"b",decimal_odds:1.8,source_id:"s",captured_at:"2026-11-01T09:55:00Z",verified:true}];
 assert.equal(analytics.compareFormEdge(forecast,prices,{expectedSelections:["home","draw","away"]}).reason,"invalid_forecast_contract");
 const own={...forecast,producer:"OMEGAPLUS"};
 assert.equal(analytics.compareFormEdge(own,prices,{expectedSelections:["home","draw","away"]}).reason,"incomplete_or_ambiguous_price_book");
 const full=["home","draw","away"].map((selection,i)=>({...prices[0],selection,decimal_odds:[1.8,3.5,4.5][i],captured_at:"2026-11-01T08:00:00Z"}));
 assert.equal(analytics.compareFormEdge(own,full,{expectedSelections:["home","draw","away"],maxPriceAgeMinutes:30}).reason,"stale_market_price");
});
