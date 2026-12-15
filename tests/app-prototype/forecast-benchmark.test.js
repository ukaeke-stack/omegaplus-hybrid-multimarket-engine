const test=require("node:test");
const assert=require("node:assert/strict");
global.OmegaForecastEvaluation=require("../../app-prototype/forecast-evaluation.js");
const {buildComparisons}=require("../../app-prototype/forecast-benchmark.js");
function pair(id,version,probability=.7,market="over_2_5"){
 const snapshot={result:{result_id:"result-"+id+"-"+version,generated_at:"2026-12-14T09:00:00Z",model:{name:"OMEGAPLUS",version},forecasts:[{fixture_id:"fixture-"+id,markets:[{market_key:market,selected_outcome_key:"yes",outcomes:[{key:"yes",probability},{key:"no",probability:1-probability}]}]}]}};
 const settlement={schema_version:"1.0",settlement_id:"settlement-"+id+"-"+version,fixture_id:"fixture-"+id,result_id:"result-"+id+"-"+version,market_key:market,status:"settled",actual_outcome_key:"yes",settled_at:"2026-12-14T12:00:00Z",verified:true,sources:[{source_id:"official",source_type:"fixture_provider"}]};
 return {snapshot,settlement};
}
test("pairs models only on identical fixture, market and actual outcome",()=>{const r=buildComparisons([pair("1","1.0"),pair("1","2.0",.8),pair("2","1.0")],{minPairedSampleSize:2});assert.equal(r.comparisons.length,1);assert.equal(r.comparisons[0].paired_sample_size,1);assert.equal(r.comparisons[0].status,"insufficient_paired_sample");});
test("withholds metrics below minimum paired sample size",()=>{const r=buildComparisons([pair("1","1"),pair("1","2",.8)],{minPairedSampleSize:2});assert.equal(r.comparisons[0].brier_difference_a_minus_b,null);assert.equal(r.comparisons[0].bootstrap_95_percentile_interval,null);});
test("computes deterministic paired Brier interval at threshold",()=>{const rows=[];for(let i=0;i<35;i++){rows.push(pair(String(i),"1.0",.65));rows.push(pair(String(i),"2.0",.8));}const a=buildComparisons(rows,{minPairedSampleSize:30,bootstrapIterations:500});const b=buildComparisons(rows,{minPairedSampleSize:30,bootstrapIterations:500});assert.equal(a.comparisons[0].status,"descriptive_interval_available");assert.deepEqual(a.comparisons[0].bootstrap_95_percentile_interval,b.comparisons[0].bootstrap_95_percentile_interval);assert.ok(a.comparisons[0].brier_difference_a_minus_b<0);});
test("does not compare across different markets",()=>{const r=buildComparisons([pair("1","1","0.7","over_2_5"),pair("1","2","0.8","match_result")],{minPairedSampleSize:2});assert.equal(r.comparisons.length,0);});
test("rejects duplicate settlement IDs and reports count",()=>{const a=pair("1","1"),b=pair("2","1");b.settlement.settlement_id=a.settlement.settlement_id;const r=buildComparisons([a,b],{minPairedSampleSize:2});assert.equal(r.duplicate_count,1);});
test("does not make significance or superiority claims",()=>{const r=buildComparisons([pair("1","1"),pair("1","2",.8)],{minPairedSampleSize:2});assert.equal(r.guardrails.statistical_significance_claims_allowed,false);assert.equal(r.guardrails.model_superiority_claims_allowed,false);});
test("rejects non-array input and applies conservative defaults",()=>{assert.equal(buildComparisons(null).code,"records_array_required");const r=buildComparisons([]);assert.equal(r.minimum_paired_sample_size,30);assert.equal(r.bootstrap_iterations,2000);});
