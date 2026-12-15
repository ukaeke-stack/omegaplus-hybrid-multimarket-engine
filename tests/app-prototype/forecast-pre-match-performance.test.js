const test=require("node:test");
const assert=require("node:assert/strict");
global.OmegaForecastEvaluation=require("../../app-prototype/forecast-evaluation.js");
global.OmegaForecastTemporalIntegrity=require("../../app-prototype/forecast-temporal-integrity.js");
global.OmegaForecastPerformanceReport=require("../../app-prototype/forecast-performance-report.js");
const {buildPreMatchReport}=require("../../app-prototype/forecast-pre-match-performance.js");
function pair(id,generated="2026-12-14T09:00:00Z"){
 const snapshot={result:{result_id:"result-"+id,generated_at:generated,model:{name:"OMEGAPLUS",version:"1.0"},forecasts:[{fixture_id:"fixture-"+id,markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:.7},{key:"no",probability:.3}]}]}]}};
 const settlement={schema_version:"1.0",settlement_id:"settlement-"+id,fixture_id:"fixture-"+id,result_id:"result-"+id,market_key:"over_2_5",status:"settled",actual_outcome_key:"yes",settled_at:"2026-12-14T12:00:00Z",verified:true,sources:[{source_id:"official-"+id,source_type:"fixture_provider"}]};
 return {snapshot,settlement,fixture_timing:{fixture_id:"fixture-"+id,kickoff_at:"2026-12-14T10:00:00Z",verified:true,sources:[{source_id:"schedule-"+id,source_type:"fixture_provider"}]}};
}
test("only temporally verified pre-match records enter historical metrics",()=>{const a=pair("a"),b=pair("b","2026-12-14T10:00:00Z"),c=pair("c");delete c.fixture_timing;const r=buildPreMatchReport([a,b,c],{minSampleSize:1});assert.equal(r.pre_match_eligible_count,1);assert.equal(r.forecast_after_kickoff_count,1);assert.equal(r.unknown_timing_count,1);assert.equal(r.performance.eligible_count,1);assert.equal(r.performance.groups[0].sample_size,1);});
test("matching verified timing produces pre-match report eligibility",()=>{const r=buildPreMatchReport([pair("a")],{minSampleSize:1});assert.equal(r.records[0].status,"pre_match_timing_verified");assert.equal(r.performance.integrity.pre_match_status,"not_assessed");});
test("does not infer pre-match status from absent fixture timing",()=>{const x=pair("a");delete x.fixture_timing;const r=buildPreMatchReport([x],{minSampleSize:1});assert.equal(r.pre_match_eligible_count,0);assert.equal(r.performance.groups.length,0);assert.equal(r.unknown_timing_count,1);});
test("invalid settlement evidence never enters the pre-match subset",()=>{const x=pair("a");x.settlement.fixture_id="other";const r=buildPreMatchReport([x],{minSampleSize:1});assert.equal(r.pre_match_eligible_count,0);assert.equal(r.invalid_or_unreconciled_count,1);});
test("pre-match metrics still obey APP-23 minimum sample threshold",()=>{const r=buildPreMatchReport([pair("a"),pair("b")]);assert.equal(r.performance.groups[0].status,"insufficient_sample");assert.equal(r.performance.groups[0].metrics,null);});
test("rejects non-array input",()=>assert.equal(buildPreMatchReport(null).code,"records_array_required"));
