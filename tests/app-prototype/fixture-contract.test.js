const test=require("node:test");
const assert=require("node:assert/strict");
const {validateFixtureRecord,validateFixtureCatalogue}=require("../../app-prototype/fixture-contract.js");
const NOW=Date.parse("2026-12-14T12:00:00.000Z");
function fixture(overrides={}){return {id:"fixture-1",home:"Northbridge",away:"Harbour",competition:"Premier Division",country:"England",date:"2026-12-15",kickoff:"18:30",time_zone:"Africa/Lagos",status:"scheduled",source_id:"provider-x",source_name:"Provider X",verified:false,live:false,as_of:"2026-12-14T11:00:00.000Z",...overrides};}
test("accepts a well-formed, timestamped unverified record without upgrading it",()=>{const r=validateFixtureRecord(fixture(),{now:NOW});assert.equal(r.status,"valid_unverified");assert.deepEqual(r.issues,[]);});
test("rejects missing required fields",()=>{const f=fixture();delete f.competition;const r=validateFixtureRecord(f,{now:NOW});assert.equal(r.status,"invalid");assert.ok(r.issues.includes("required_competition"));});
test("rejects identical home and away teams",()=>assert.ok(validateFixtureRecord(fixture({away:" northbridge "}),{now:NOW}).issues.includes("teams_must_differ")));
test("rejects impossible ISO calendar dates",()=>assert.ok(validateFixtureRecord(fixture({date:"2026-02-30"}),{now:NOW}).issues.includes("invalid_kickoff_date")));
test("rejects malformed and out-of-range kickoff times",()=>assert.ok(validateFixtureRecord(fixture({kickoff:"24:61"}),{now:NOW}).issues.includes("invalid_kickoff_time")));
test("rejects invalid IANA timezone",()=>assert.ok(validateFixtureRecord(fixture({time_zone:"Mars/Olympus"}),{now:NOW}).issues.includes("invalid_time_zone")));
test("rejects unsupported fixture status",()=>assert.ok(validateFixtureRecord(fixture({status:"unknown"}),{now:NOW}).issues.includes("invalid_fixture_status")));
test("missing source timestamp means freshness is unknown",()=>{const r=validateFixtureRecord(fixture({as_of:null}),{now:NOW});assert.equal(r.status,"freshness_unknown");assert.ok(r.issues.includes("source_timestamp_missing"));});
test("stale source timestamp is rejected as stale",()=>assert.equal(validateFixtureRecord(fixture({as_of:"2026-12-14T00:00:00.000Z"}),{now:NOW,maxAgeMs:3600000}).status,"stale"));
test("future source timestamp is invalid",()=>assert.ok(validateFixtureRecord(fixture({as_of:"2026-12-14T13:00:00.000Z"}),{now:NOW}).issues.includes("source_timestamp_in_future")));
test("schema validity does not upgrade unverified provider data",()=>assert.equal(validateFixtureRecord(fixture({verified:false}),{now:NOW}).status,"valid_unverified"));
test("verified provider flag is retained only when supplied",()=>assert.equal(validateFixtureRecord(fixture({verified:true}),{now:NOW}).status,"valid_verified"));
test("duplicate IDs invalidate every record with that ID",()=>{const rs=validateFixtureCatalogue([fixture(),fixture({home:"Another"})],{now:NOW});assert.ok(rs.every(r=>r.status==="invalid"&&r.issues.includes("duplicate_fixture_id")));});

test("forecast readiness blocks unverified, freshness-unknown fixture even with market and provider",()=>{
 const {assessForecastReadiness}=require("../../app-prototype/fixture-contract.js");
 const r=assessForecastReadiness([fixture({verified:false,as_of:null})],["fixture-1"],{"fixture-1":"over_2_5"},true,{now:NOW});
 assert.equal(r.ready,false);assert.ok(r.blockers.includes("fixture_fixture-1_freshness_unknown"));
});
test("forecast readiness requires a market assignment",()=>{
 const {assessForecastReadiness}=require("../../app-prototype/fixture-contract.js");
 const r=assessForecastReadiness([fixture({verified:true})],["fixture-1"],{},true,{now:NOW});
 assert.ok(r.blockers.includes("market_missing_fixture-1"));
});
test("forecast readiness blocks when provider is unavailable",()=>{
 const {assessForecastReadiness}=require("../../app-prototype/fixture-contract.js");
 const r=assessForecastReadiness([fixture({verified:true})],["fixture-1"],{"fixture-1":"over_2_5"},false,{now:NOW});
 assert.ok(r.blockers.includes("forecast_provider_unavailable"));
});
test("forecast readiness permits only valid verified fresh fixtures with markets and provider",()=>{
 const {assessForecastReadiness}=require("../../app-prototype/fixture-contract.js");
 const r=assessForecastReadiness([fixture({verified:true})],["fixture-1"],{"fixture-1":"over_2_5"},true,{now:NOW});
 assert.equal(r.ready,true);assert.deepEqual(r.blockers,[]);
});
