const test=require("node:test");
const assert=require("node:assert/strict");
const {validateResearchRequest}=require("../../app-prototype/research-request-contract.js");
const {serializeResearchRequest}=require("../../app-prototype/research-request-serializer.js");
const {createResearchRequestLifecycle,createMemoryRepository}=require("../../app-prototype/research-request-lifecycle.js");
function request(){return {schema_version:"omegaplus.research-set.v1",record_type:"research_only_not_betting_slip",created_at:"2026-12-14T12:00:00.000Z",source:"static_app_prototype_sample_data",submission_enabled:false,fixtures:[{fixture_id:"fx-101",home_team:"Northbridge FC",away_team:"Harbour Athletic",competition:"Premier Division",country:"England",kickoff_date:"2026-12-15",kickoff_time:"18:30",time_zone:"Africa/Lagos",fixture_status:"scheduled",market_key:"over_2_5",data_verified:false,contract_status:"freshness_unknown",contract_issues:["source_timestamp_missing"]}],validation:{unique_fixture_count:1,market_assignments_complete:true,fixture_contract_blockers:["fixture_fx-101_freshness_unknown","forecast_provider_unavailable"],forecast_ready:false,fixtures_verified:false,forecast_api_connected:false},forecast_readiness:{ready:false,blockers:["fixture_fx-101_freshness_unknown","forecast_provider_unavailable"]}};}
function setup(){let n=0;const repo=createMemoryRepository();const manager=createResearchRequestLifecycle({validator:validateResearchRequest,serializer:serializeResearchRequest,repository:repo,idFactory:()=> "id-"+(++n),clock:()=> "2026-12-14T12:00:00.000Z"});return {manager,repo};}
test("request progresses draft -> validated -> prepared without submitting",()=>{const {manager}=setup(),created=manager.create(request());assert.equal(created.record.status,"draft");const valid=manager.validate(created.record.request_id);assert.equal(valid.record.status,"validated");const prepared=manager.prepare(created.record.request_id);assert.equal(prepared.record.status,"prepared");assert.equal(prepared.record.prepared.submitted,false);assert.equal(prepared.record.prepared.status,"prepared_not_submitted");});
test("preparation is idempotent and retains request and correlation identities",()=>{const {manager}=setup(),created=manager.create(request()),first=manager.prepare(created.record.request_id),second=manager.prepare(created.record.request_id);assert.equal(second.idempotent,true);assert.equal(second.record.request_id,first.record.request_id);assert.equal(second.record.correlation_id,first.record.correlation_id);assert.equal(second.record.events.length,first.record.events.length);assert.equal(second.record.prepared.body,first.record.prepared.body);});
test("identical request content reuses an existing non-cancelled lifecycle",()=>{const {manager}=setup(),first=manager.create(request()),second=manager.create(request());assert.equal(first.created,true);assert.equal(second.created,false);assert.equal(second.record.request_id,first.record.request_id);});
test("different request content receives a distinct request identity",()=>{const {manager}=setup(),first=manager.create(request()),changed=request();changed.fixtures[0].market_key="match_result";const second=manager.create(changed);assert.notEqual(second.record.request_id,first.record.request_id);assert.notEqual(second.record.correlation_id,first.record.correlation_id);});
test("invalid requests transition to rejected and cannot be prepared",()=>{const {manager}=setup(),invalid=request();invalid.fixtures[0].market_key="unknown";const created=manager.create(invalid),result=manager.prepare(created.record.request_id);assert.equal(result.record.status,"rejected");assert.ok(result.errors.length);assert.equal(result.record.prepared,null);});
test("illegal transitions and submission attempts are blocked",()=>{const {manager}=setup(),created=manager.create(request());assert.equal(manager.cancel(created.record.request_id).record.status,"cancelled");assert.equal(manager.prepare(created.record.request_id).error.code,"invalid_state_transition");assert.equal(manager.submit(created.record.request_id).error.code,"submission_disabled");});
test("prepared records survive manager recreation through the repository boundary",()=>{const repo=createMemoryRepository();let n=0;const opts={validator:validateResearchRequest,serializer:serializeResearchRequest,repository:repo,idFactory:()=> "persist-"+(++n),clock:()=> "2026-12-14T12:00:00.000Z"};const one=createResearchRequestLifecycle(opts),created=one.create(request());one.prepare(created.record.request_id);const two=createResearchRequestLifecycle(opts);assert.equal(two.get(created.record.request_id).status,"prepared");});
test("cancelled requests are not reused for a new identical request",()=>{const {manager}=setup(),first=manager.create(request());manager.cancel(first.record.request_id);const second=manager.create(request());assert.notEqual(second.record.request_id,first.record.request_id);});
test("event history records creation and state transitions",()=>{const {manager}=setup(),created=manager.create(request()),prepared=manager.prepare(created.record.request_id);assert.deepEqual(prepared.record.events.map(e=>e.type),["created","state_changed","state_changed"]);});

test("storage repository persists lifecycle records through an injected storage adapter",()=>{const values=new Map(),storage={getItem:key=>values.get(key)||null,setItem:(key,value)=>values.set(key,value)},repo=require("../../app-prototype/research-request-lifecycle.js").createStorageRepository(storage,"test.lifecycle"),record={request_id:"stored-1",status:"draft",events:[]};repo.save(record);assert.deepEqual(repo.get("stored-1"),record);assert.deepEqual(repo.list(),[record]);});
test("storage repository reports malformed stored data rather than silently resetting it",()=>{const storage={getItem:()=>"{}",setItem(){}};const repo=require("../../app-prototype/research-request-lifecycle.js").createStorageRepository(storage,"broken");assert.throws(()=>repo.list(),/malformed/);});

test("history listing returns isolated snapshots ordered by repository insertion",()=>{const {manager}=setup(),first=manager.create(request()),secondRequest=request();secondRequest.fixtures[0].fixture_id="fx-102";const second=manager.create(secondRequest);const history=manager.list();assert.equal(history.length,2);assert.equal(history[0].request_id,first.record.request_id);history[0].request.fixtures[0].home_team="mutated";assert.equal(manager.get(first.record.request_id).request.fixtures[0].home_team,"Northbridge FC");assert.equal(manager.list().find(x=>x.request_id===first.record.request_id).request.fixtures[0].home_team,"Northbridge FC");});
test("history remains available after manager recreation with session storage repository",()=>{const values=new Map(),storage={getItem:key=>values.get(key)||null,setItem:(key,value)=>values.set(key,value)},repo=require("../../app-prototype/research-request-lifecycle.js").createStorageRepository(storage,"history"),opts={validator:validateResearchRequest,serializer:serializeResearchRequest,repository:repo,idFactory:(()=>{let n=0;return ()=>"history-"+(++n);})(),clock:()=>"2026-12-14T12:00:00.000Z"},one=createResearchRequestLifecycle(opts),created=one.create(request());one.prepare(created.record.request_id);const two=createResearchRequestLifecycle(opts);assert.equal(two.list().length,1);assert.equal(two.list()[0].status,"prepared");});

test("account-scoped history isolates reads and listings over a shared repository",()=>{
 const {createAccountScopedRepository}=require("../../app-prototype/research-request-lifecycle.js");
 const shared=createMemoryRepository(),a=createAccountScopedRepository(shared,"account-a"),b=createAccountScopedRepository(shared,"account-b");
 a.save({request_id:"same-id",status:"prepared",request:{owner:"A"}});
 b.save({request_id:"same-id",status:"draft",request:{owner:"B"}});
 assert.equal(a.get("same-id").request.owner,"A");
 assert.equal(b.get("same-id").request.owner,"B");
 assert.deepEqual(a.list().map(x=>x.request_id),["same-id"]);
 assert.deepEqual(b.list().map(x=>x.request_id),["same-id"]);
 assert.equal(a.get("missing"),null);
});

test("account-scoped history namespaces colliding IDs in persistent storage",()=>{
 const {createAccountScopedRepository,createStorageRepository}=require("../../app-prototype/research-request-lifecycle.js");
 const values=new Map(),storage={getItem:key=>values.get(key)||null,setItem:(key,value)=>values.set(key,value)};
 const shared=createStorageRepository(storage,"shared-history");
 const a=createAccountScopedRepository(shared,"account-a"),b=createAccountScopedRepository(shared,"account-b");
 a.save({request_id:"req-1",status:"prepared",request:{owner:"A"}});
 b.save({request_id:"req-1",status:"prepared",request:{owner:"B"}});
 assert.equal(a.get("req-1").request.owner,"A");
 assert.equal(b.get("req-1").request.owner,"B");
 assert.equal(shared.list().length,2);
});

test("account-scoped repository requires an explicit scope and rejects cross-scope writes",()=>{
 const {createAccountScopedRepository}=require("../../app-prototype/research-request-lifecycle.js");
 const shared=createMemoryRepository();
 assert.throws(()=>createAccountScopedRepository(shared," "),/account scope/);
 const a=createAccountScopedRepository(shared,"account-a");
 assert.throws(()=>a.save({request_id:"req-1",account_scope_id:"account-b"}),/different account scope/);
});
