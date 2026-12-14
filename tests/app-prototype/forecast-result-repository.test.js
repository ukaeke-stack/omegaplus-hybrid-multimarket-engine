const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const api=require("../../app-prototype/forecast-result-repository.js");
const {validateForecastResult}=require("../../app-prototype/forecast-result-contract.js");
const {validateResponse}=require("../../app-prototype/research-job-response.js");
const result={
 schema_version:"1.0",result_id:"result-21",request_id:"request-21",generated_at:"2026-12-14T10:05:00Z",
 model:{name:"omegaplus-research",version:"0.2.0",calibration:{status:"unknown"}},
 forecasts:[{fixture_id:"fixture-21",markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:0.62},{key:"no",probability:0.38}],confidence:{score:0.7,basis:"model_ensemble"},uncertainty:{level:"medium",explanation:"Limited sample."}}]}],
 provenance:{sources:[{source_id:"provider-21",source_type:"statistics_provider"}],data_as_of:"2026-12-14T10:00:00Z"}
};
const job=(overrides={})=>({schema_version:"1.0",request_id:"request-21",job_id:"job-21",status:"completed",created_at:"2026-12-14T10:00:00Z",updated_at:"2026-12-14T10:05:00Z",result,...overrides});
const make=(adapter=api.createMemoryAdapter())=>api.createForecastResultRepository({adapter,validateResult:validateForecastResult,validateJob:validateResponse,clock:()=>"2026-12-14T10:06:00Z"});
test("persists a validated completed result with request, job and result identity",()=>{
 const repo=make(),saved=repo.insertCompleted(job());
 assert.equal(saved.ok,true);assert.equal(saved.inserted,true);assert.equal(saved.record.request_id,"request-21");assert.equal(saved.record.job_id,"job-21");assert.equal(saved.record.result_id,"result-21");assert.equal(repo.count(),1);
});
test("retrieves by result, request and job ID and supports filtered history",()=>{
 const repo=make();repo.insertCompleted(job());
 for(const record of [repo.getByResultId("result-21"),repo.getByRequestId("request-21"),repo.getByJobId("job-21")])assert.equal(record.result.result_id,"result-21");
 assert.equal(repo.list({request_id:"request-21"}).length,1);assert.equal(repo.list({job_id:"missing"}).length,0);
});
test("same completed result is idempotent and does not create a duplicate",()=>{
 const repo=make();const first=repo.insertCompleted(job()),second=repo.insertCompleted(job());
 assert.equal(first.inserted,true);assert.equal(second.inserted,false);assert.equal(second.idempotent,true);assert.equal(repo.count(),1);
});
test("rejects result ID, request ID or job ID collisions with different identities or content",()=>{
 const repo=make();repo.insertCompleted(job());
 assert.equal(repo.insertCompleted(job({job_id:"job-other"})).error.code,"duplicate_identity_conflict");
 assert.equal(repo.insertCompleted(job({result:{...result,result_id:"result-other"}})).error.code,"duplicate_identity_conflict");
 assert.equal(repo.insertCompleted(job({result:{...result,forecasts:result.forecasts.map(f=>({...f,fixture_id:"different"}))}})).error.code,"duplicate_identity_conflict");
 assert.equal(repo.count(),1);
});
test("rejects invalid, failed, abstained and non-completed job envelopes",()=>{
 const repo=make();
 assert.equal(repo.insertCompleted({...job(),status:"failed",result:undefined,error:{code:"provider_down"}}).error.code,"completed_job_required");
 assert.equal(repo.insertCompleted({...job(),status:"abstained",result:undefined,abstention:{reason_code:"insufficient_data"}}).error.code,"completed_job_required");
 assert.equal(repo.insertCompleted({...job(),status:"processing",result:undefined}).error.code,"completed_job_required");
 assert.equal(repo.insertCompleted({...job(),unexpected:true}).error.code,"invalid_job_response");
 assert.equal(repo.count(),0);
});
test("rejects result/request mismatch and invalid result payloads",()=>{
 const repo=make();
 assert.equal(repo.insertCompleted(job({request_id:"different-request"})).error.code,"request_identity_mismatch");
 assert.equal(repo.insertCompleted(job({result:{...result,forecasts:[]}})).error.code,"invalid_forecast_result");
 assert.equal(repo.count(),0);
});
test("storage adapter recovers records after repository recreation",()=>{
 const values=new Map(),storage={getItem:key=>values.has(key)?values.get(key):null,setItem:(key,value)=>values.set(key,value)};
 const adapter=api.createStorageAdapter(storage,"test.forecasts"),first=make(adapter);
 first.insertCompleted(job());
 const second=make(api.createStorageAdapter(storage,"test.forecasts"));
 assert.equal(second.count(),1);assert.equal(second.getByJobId("job-21").result.result_id,"result-21");
});
test("storage adapter rejects corrupt JSON and malformed envelopes without resetting",()=>{
 for(const raw of ["{broken","{}",JSON.stringify({schema_version:"9.0",records:[]}),JSON.stringify({schema_version:"1.0",records:{}})]){
  const storage={getItem:()=>raw,setItem(){}};const repo=make(api.createStorageAdapter(storage,"corrupt"));
  assert.throws(()=>repo.list());
 }
});
test("repository detects invalid or duplicated records during recovery",()=>{
 const corrupted=[{schema_version:"1.0",result_id:"bad",request_id:"r",job_id:"j",stored_at:"2026-12-14T10:00:00Z",result:{}}];
 const repo=make(api.createMemoryAdapter(corrupted));assert.throws(()=>repo.count(),/invalid record/);
});
test("stored snapshots are isolated from caller mutation",()=>{
 const repo=make(),saved=repo.insertCompleted(job());saved.record.result.forecasts[0].fixture_id="tampered";
 assert.equal(repo.getByResultId("result-21").result.forecasts[0].fixture_id,"fixture-21");
});
test("repository is an injected persistence boundary with no implicit network or timer behavior",()=>{
 const source=fs.readFileSync(require.resolve("../../app-prototype/forecast-result-repository.js"),"utf8");
 assert.doesNotMatch(source,/\b(fetch|XMLHttpRequest|setTimeout|setInterval)\s*\(/);
});
