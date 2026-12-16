const test=require("node:test");
const assert=require("node:assert/strict");
const api=require("../../app-prototype/match-centre-data.js");
const NOW=Date.parse("2026-12-16T12:00:00Z");
function fixture(overrides={}){
 return {fixture_id:"fx-1",kickoff_utc:"2026-12-16T15:30:00Z",status:"scheduled",season:"2026/27",
  competition:{id:"league-1",name:"Premier Division",country:"Nigeria"},
  home_team:{id:"team-a",name:"Alpha FC"},away_team:{id:"team-b",name:"Beta FC"},
  source:{provider:"official-feed",record_id:"source-fx-1",fingerprint:"sha256:abc",retrieved_at_utc:"2026-12-16T11:30:00Z"},
  verified:true,...overrides};
}
test("validates canonical fixture identity, UTC kickoff and full provenance",()=>{
 assert.equal(api.validateFixture(fixture(),{now:NOW}).valid,true);
 assert.ok(api.validateFixture(fixture({source:{provider:"",record_id:"x",fingerprint:"x",retrieved_at_utc:"2026-12-16T11:00:00Z"}}),{now:NOW}).errors.includes("missing_source_provider"));
});
test("rejects invalid teams, status, timestamp and incomplete completed scores",()=>{
 assert.ok(api.validateFixture(fixture({away_team:{id:"team-a",name:"Alpha FC"}}),{now:NOW}).errors.includes("teams_must_differ"));
 assert.ok(api.validateFixture(fixture({status:"unknown"}),{now:NOW}).errors.includes("invalid_status"));
 assert.ok(api.validateFixture(fixture({kickoff_utc:"2026-12-16 15:30"}),{now:NOW}).errors.includes("invalid_kickoff_utc"));
 assert.ok(api.validateFixture(fixture({status:"completed"}),{now:NOW}).errors.includes("invalid_home_goals"));
});
test("rejects duplicate IDs and conflicting canonical identities across all copies",()=>{
 const rows=api.validateCatalogue([fixture(),fixture({fixture_id:"fx-2"})],{now:NOW});
 assert.ok(rows.every(r=>!r.valid&&r.errors.includes("conflicting_fixture_identity")));
 const dup=api.validateCatalogue([fixture(),fixture()],{now:NOW});
 assert.ok(dup.every(r=>r.errors.includes("duplicate_fixture_id")));
});
test("marks stale and future source retrieval timestamps instead of silently accepting them",()=>{
 assert.equal(api.validateFixture(fixture({source:{...fixture().source,retrieved_at_utc:"2026-12-16T00:00:00Z"}}),{now:NOW,maxAgeMs:3600000}).freshness,"stale");
 assert.ok(api.validateFixture(fixture({source:{...fixture().source,retrieved_at_utc:"2026-12-16T13:00:00Z"}}),{now:NOW}).errors.includes("source_timestamp_in_future"));
});
test("filters fresh fixtures by Nigeria calendar date, status, competition and search",()=>{
 const rows=[fixture(),fixture({fixture_id:"fx-2",kickoff_utc:"2026-12-16T18:00:00Z",status:"live",source:{...fixture().source,record_id:"fx-2"}}),fixture({fixture_id:"fx-3",kickoff_utc:"2026-12-17T00:30:00Z",source:{...fixture().source,record_id:"fx-3"}})];
 assert.equal(api.filterFixtures(rows,{date:"2026-12-16",status:"all",now:NOW}).length,2);
 assert.equal(api.filterFixtures(rows,{date:"2026-12-16",status:"live",now:NOW})[0].fixture.fixture_id,"fx-2");
 assert.equal(api.filterFixtures(rows,{date:"2026-12-16",query:"alpha",competitionId:"league-1",country:"Nigeria",now:NOW}).length,2);
});
test("formats UTC kickoff into Nigeria WAT without assuming source timezone",()=>{
 assert.equal(api.formatDateWAT("2026-12-16T23:30:00Z"),"2026-12-17");
 assert.equal(api.formatKickoffWAT("2026-12-16T15:30:00Z"),"16:30");
});
test("summary preserves verified and unverified counts and does not promote records",()=>{
 const rows=[fixture(),fixture({fixture_id:"fx-2",verified:false,home_team:{id:"team-c",name:"Gamma FC"},source:{...fixture().source,record_id:"fx-2"}})];
 const s=api.summarize(rows,{now:NOW});
 assert.deepEqual([s.total,s.valid_fresh,s.verified,s.unverified],[2,2,1,1]);
});
