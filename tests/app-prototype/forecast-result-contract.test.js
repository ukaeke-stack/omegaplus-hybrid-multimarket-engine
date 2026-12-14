const test=require("node:test");
const assert=require("node:assert/strict");
const {validateForecastResult}=require("../../app-prototype/forecast-result-contract.js");
const valid={
 schema_version:"1.0",result_id:"res-1",request_id:"req-1",generated_at:"2026-12-14T10:05:00Z",
 model:{name:"omegaplus-research",version:"0.1.0",calibration:{status:"unknown"}},
 forecasts:[{fixture_id:"fx-1",markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:0.61},{key:"no",probability:0.39}],confidence:{score:0.61,basis:"heuristic"},uncertainty:{level:"medium",explanation:"Limited verified historical sample.",interval:{lower:0.52,upper:0.69}}}]}],
 provenance:{sources:[{source_id:"provider-a",source_type:"statistics_provider",retrieved_at:"2026-12-14T10:00:00Z"}],data_as_of:"2026-12-14T10:00:00Z"},warnings:[]
};
test("accepts valid forecast result and explicit provenance",()=>assert.equal(validateForecastResult(valid).valid,true));
test("rejects missing identifiers, unknown fields and malformed timestamps",()=>{
 assert.equal(validateForecastResult({...valid,result_id:""}).valid,false);
 assert.equal(validateForecastResult({...valid,extra:true}).valid,false);
 assert.equal(validateForecastResult({...valid,generated_at:"yesterday"}).valid,false);
});
test("probabilities must be finite, bounded and sum to one",()=>{
 const bad=structuredClone(valid);bad.forecasts[0].markets[0].outcomes[0].probability=1.2;
 assert.equal(validateForecastResult(bad).valid,false);
 const sum=structuredClone(valid);sum.forecasts[0].markets[0].outcomes[0].probability=0.5;
 assert.ok(validateForecastResult(sum).errors.some(e=>e.code==="probabilities_must_sum_to_one"));
});
test("rejects duplicate fixture, market and outcome identities",()=>{
 const a=structuredClone(valid);a.forecasts.push(structuredClone(a.forecasts[0]));
 assert.ok(validateForecastResult(a).errors.some(e=>e.code==="duplicate_fixture_id"));
 const b=structuredClone(valid);b.forecasts[0].markets.push(structuredClone(b.forecasts[0].markets[0]));
 assert.ok(validateForecastResult(b).errors.some(e=>e.code==="duplicate_market_key"));
 const c=structuredClone(valid);c.forecasts[0].markets[0].outcomes[1].key="yes";
 assert.ok(validateForecastResult(c).errors.some(e=>e.code==="duplicate_outcome_key"));
});
test("selected outcome must exist and uncertainty interval must be ordered",()=>{
 const a=structuredClone(valid);a.forecasts[0].markets[0].selected_outcome_key="draw";
 assert.equal(validateForecastResult(a).valid,false);
 const b=structuredClone(valid);b.forecasts[0].markets[0].uncertainty.interval={lower:0.8,upper:0.2};
 assert.equal(validateForecastResult(b).valid,false);
});
test("calibrated model claims require method, dataset and calibration timestamp",()=>{
 const bad=structuredClone(valid);bad.model.calibration={status:"calibrated"};
 assert.ok(validateForecastResult(bad).errors.some(e=>e.code==="calibration_evidence_required"));
});
test("confidence and provenance metadata are constrained",()=>{
 const a=structuredClone(valid);a.forecasts[0].markets[0].confidence={score:1.4,basis:"guess"};
 assert.equal(validateForecastResult(a).valid,false);
 const b=structuredClone(valid);b.provenance.sources[0].source_type="unverified_magic";
 assert.equal(validateForecastResult(b).valid,false);
});
test("validator contains no direct network or timer calls",()=>{
 const fs=require("node:fs");const src=fs.readFileSync(require.resolve("../../app-prototype/forecast-result-contract.js"),"utf8");
 assert.doesNotMatch(src,/\b(fetch|XMLHttpRequest|setTimeout|setInterval)\s*\(/);
});