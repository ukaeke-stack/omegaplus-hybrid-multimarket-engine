const test=require("node:test");
const assert=require("node:assert/strict");
global.OmegaForecastEvaluation=require("../../app-prototype/forecast-evaluation.js");
const {audit}=require("../../app-prototype/forecast-temporal-integrity.js");
function record(id,forecast="2026-12-14T09:00:00Z",kickoff="2026-12-14T10:00:00Z",settled="2026-12-14T12:00:00Z"){
 const snapshot={result:{result_id:"r-"+id,generated_at:forecast,model:{name:"OMEGAPLUS",version:"1"},forecasts:[{fixture_id:"f-"+id,markets:[{market_key:"goals",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:.7},{key:"no",probability:.3}]}]}]}};
 const settlement={schema_version:"1.0",settlement_id:"s-"+id,fixture_id:"f-"+id,result_id:"r-"+id,market_key:"goals",status:"settled",actual_outcome_key:"yes",settled_at:settled,verified:true,sources:[{source_id:"result-feed",source_type:"fixture_provider"}]};
 const fixture_timing={fixture_id:"f-"+id,kickoff_at:kickoff,verified:true,sources:[{source_id:"official-fixture-feed",source_type:"fixture_provider"}]};
 return {snapshot,settlement,fixture_timing};
}
test("marks reconciled forecasts generated before verified kickoff as pre-match eligible",()=>{const r=audit([record("1")]);assert.equal(r.pre_match_verified_count,1);assert.equal(r.records[0].status,"pre_match_timing_verified");assert.equal(r.records[0].timing.forecast_lead_time_ms,3600000);});
test("excludes forecasts generated at or after kickoff",()=>{for(const time of ["2026-12-14T10:00:00Z","2026-12-14T10:01:00Z"]){const r=audit([record("1",time)]);assert.equal(r.forecast_after_kickoff_count,1);assert.equal(r.records[0].pre_match_performance_eligible,false);}});
test("does not infer eligibility when kickoff evidence is missing or unverified",()=>{const a=record("1");delete a.fixture_timing;const b=record("2");b.fixture_timing.verified=false;assert.equal(audit([a,b]).unknown_count,2);});
test("rejects mismatched fixture timing identity",()=>{const a=record("1");a.fixture_timing.fixture_id="another-fixture";assert.equal(audit([a]).invalid_count,1);});
test("requires timezone-qualified timestamps",()=>{const r=audit([record("1","2026-12-14T09:00:00","2026-12-14T10:00:00Z")]);assert.equal(r.unknown_count,1);});
test("rejects settlement timestamps preceding kickoff",()=>{const r=audit([record("1","2026-12-14T09:00:00Z","2026-12-14T10:00:00Z","2026-12-14T09:59:59Z")]);assert.equal(r.invalid_count,1);});
test("rejects unverified or invalid settlement evidence",()=>{const a=record("1");a.settlement.verified=false;const r=audit([a]);assert.equal(r.invalid_count,1);});
test("does not claim provider authentication or model superiority",()=>{const r=audit([record("1")]);assert.equal(r.guardrails.provider_authenticity_established,false);assert.equal(r.guardrails.fixture_timing_source_authentication,"not_independently_verified");});
test("rejects non-array input",()=>{assert.equal(audit(null).code,"records_array_required");});
