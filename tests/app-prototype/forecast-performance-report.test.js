const test=require("node:test");
const assert=require("node:assert/strict");
global.OmegaForecastEvaluation=require("../../app-prototype/forecast-evaluation.js");
const {buildReport}=require("../../app-prototype/forecast-performance-report.js");
function pair(id,market="over_2_5",actual="yes",version="1.0"){
 const snapshot={result:{result_id:"result-"+id,generated_at:"2026-12-14T09:00:00Z",model:{name:"OMEGAPLUS",version},forecasts:[{fixture_id:"fixture-"+id,markets:[{market_key:market,selected_outcome_key:"yes",outcomes:[{key:"yes",probability:.7},{key:"no",probability:.3}]}]}]}};
 const settlement={schema_version:"1.0",settlement_id:"settlement-"+id,fixture_id:"fixture-"+id,result_id:"result-"+id,market_key:market,status:"settled",actual_outcome_key:actual,settled_at:"2026-12-14T12:00:00Z",verified:true,sources:[{source_id:"official",source_type:"fixture_provider"}]};
 return {snapshot,settlement};
}
test("groups historical metrics by model version and market",()=>{const report=buildReport([pair("1"),pair("2"),pair("3","1x2","yes","2.0")],{minSampleSize:2});assert.equal(report.groups.length,2);assert.equal(report.groups.find(g=>g.model.version==="1.0").status,"reportable");assert.equal(report.groups.find(g=>g.model.version==="2.0").status,"insufficient_sample");assert.equal(report.eligible_count,3);});
test("suppresses metrics below the configured minimum sample size",()=>{const report=buildReport([pair("1"),pair("2")],{minSampleSize:3});assert.equal(report.groups[0].metrics,null);assert.equal(report.groups[0].status,"insufficient_sample");});
test("reports metrics only when sample threshold is met",()=>{const report=buildReport([pair("1"),pair("2")],{minSampleSize:2});assert.equal(report.groups[0].metrics.mean_brier_score,.09);assert.equal(report.groups[0].metrics.selected_outcome_accuracy,1);});
test("excludes unresolved and invalid settlements and counts duplicate identities",()=>{const valid=pair("1"),voidPair=pair("2");voidPair.settlement.status="void";voidPair.settlement.verified=false;delete voidPair.settlement.actual_outcome_key;delete voidPair.settlement.settled_at;const report=buildReport([valid,voidPair,valid],{minSampleSize:1});assert.equal(report.eligible_count,1);assert.equal(report.excluded_count,2);assert.equal(report.duplicate_settlement_count,1);});
test("never labels historical records as pre-match or calibrated without required evidence",()=>{const report=buildReport([pair("1")],{minSampleSize:1});assert.equal(report.integrity.pre_match_status,"not_assessed");assert.equal(report.integrity.pre_match_performance_claims_allowed,false);assert.equal(report.integrity.calibration_status,"not_evaluated");assert.equal(report.integrity.calibration_bins,null);});
test("uses a conservative default sample threshold and validates overrides",()=>{assert.equal(buildReport([pair("1")]).minimum_sample_size,30);assert.equal(buildReport([pair("1")],{minSampleSize:0}).minimum_sample_size,30);assert.equal(buildReport([pair("1")],{minSampleSize:1}).groups[0].status,"reportable");});
test("rejects non-array report input",()=>{assert.equal(buildReport(null).code,"records_array_required");});
