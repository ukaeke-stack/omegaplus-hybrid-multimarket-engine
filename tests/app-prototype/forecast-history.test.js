const test=require("node:test");
const assert=require("node:assert/strict");
global.ResearchJobResponse=require("../../app-prototype/research-job-response.js");
global.ForecastResultContract=require("../../app-prototype/forecast-result-contract.js");
const {createForecastHistory,STORAGE_KEY}=require("../../app-prototype/forecast-history.js");
function result(overrides={}){
 return {schema_version:"1.0",result_id:"result-a",request_id:"request-a",generated_at:"2026-12-14T10:00:00Z",
 model:{name:"OMEGAPLUS",version:"1.0",calibration:{status:"unknown"}},
 forecasts:[{fixture_id:"fx-1",markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:.6},{key:"no",probability:.4}],confidence:{score:.55,basis:"heuristic"},uncertainty:{level:"medium",explanation:"Limited data."}}]}],
 provenance:{sources:[{source_id:"source-a",source_type:"statistics_provider"}],data_as_of:"2026-12-14T09:59:00Z"},...overrides};
}
function job(status,updated,extra={}){
 const base={schema_version:"1.0",request_id:"request-a",job_id:"job-a",status,created_at:"2026-12-14T09:00:00Z",updated_at:updated};
 if(status==="completed")base.result=result();
 if(status==="failed")base.error={code:"provider_timeout",retryable:true};
 if(status==="abstained")base.abstention={reason_code:"insufficient_data",explanation:"Coverage below threshold."};
 return {...base,...extra};
}
function memoryStorage(){
 const data=new Map();
 return {getItem:key=>data.has(key)?data.get(key):null,setItem:(key,value)=>data.set(key,value),removeItem:key=>data.delete(key),data};
}
test("stores only valid observations and records completed, failed and abstained outcomes",()=>{
 const history=createForecastHistory({now:()=>"2026-12-14T10:01:00Z"});
 for(const [status,time] of [["accepted","2026-12-14T09:01:00Z"],["processing","2026-12-14T09:02:00Z"],["completed","2026-12-14T09:03:00Z"]])assert.equal(history.append(job(status,time)).ok,true);
 const failed=createForecastHistory({now:()=>"2026-12-14T10:01:00Z"});
 assert.equal(failed.append(job("failed","2026-12-14T09:04:00Z",{job_id:"job-f"})).ok,true);
 assert.equal(failed.append(job("abstained","2026-12-14T09:05:00Z",{job_id:"job-x"})).ok,true);
 assert.deepEqual(failed.summary().counts,{accepted:0,queued:0,processing:0,completed:0,failed:1,abstained:1});
 assert.equal(history.summary().counts.completed,1);
});
test("rejects invalid envelopes and completed results with mismatched request identity",()=>{
 const history=createForecastHistory();
 assert.equal(history.append({status:"completed"}).code,"invalid_job_response");
 const wrong=result({request_id:"other-request"});
 assert.equal(history.append(job("completed","2026-12-14T09:03:00Z",{result:wrong})).code,"request_identity_mismatch");
 assert.equal(history.summary().total,0);
});
test("enforces valid job transition order and monotonic update timestamps",()=>{
 const history=createForecastHistory();
 assert.equal(history.append(job("processing","2026-12-14T09:02:00Z")).ok,true);
 assert.equal(history.append(job("queued","2026-12-14T09:03:00Z")).code,"invalid_job_transition");
 assert.equal(history.append(job("completed","2026-12-14T09:01:00Z")).code,"invalid_job_transition");
});
test("duplicate observations are idempotent and conflicting identity reuse is rejected",()=>{
 const history=createForecastHistory(),item=job("processing","2026-12-14T09:02:00Z");
 assert.equal(history.append(item).duplicate,false);
 assert.equal(history.append(item).duplicate,true);
 assert.equal(history.append({...item,updated_at:"2026-12-14T09:02:00Z",status:"failed",error:{code:"timeout"}}).code,"observation_identity_conflict");
 assert.equal(history.summary().total,1);
});
test("session storage persists validated snapshots and restores after recreation",()=>{
 const storage=memoryStorage(),item=job("completed","2026-12-14T09:03:00Z");
 const first=createForecastHistory({storage});assert.equal(first.append(item).persistence,"session");
 const second=createForecastHistory({storage});assert.equal(second.list().length,1);
 assert.equal(second.list()[0].job.result.result_id,"result-a");
 assert.ok(storage.data.has(STORAGE_KEY));
});
test("storage write failure falls back to readable in-memory history",()=>{
 const storage={getItem:()=>null,setItem:()=>{throw new Error("quota");}};
 const history=createForecastHistory({storage});
 const saved=history.append(job("completed","2026-12-14T09:03:00Z"));
 assert.equal(saved.ok,true);assert.equal(saved.persistence,"memory_fallback");
 assert.equal(history.list().length,1);
});
test("comparison reports matched probability deltas, confidence and model changes",()=>{
 const history=createForecastHistory();
 const old=job("completed","2026-12-14T09:03:00Z");
 assert.equal(history.append(old).ok,true);
 const newerResult=result({result_id:"result-b",generated_at:"2026-12-14T11:00:00Z",model:{name:"OMEGAPLUS",version:"2.0",calibration:{status:"uncalibrated"}},forecasts:[{fixture_id:"fx-1",markets:[{market_key:"over_2_5",selected_outcome_key:"no",outcomes:[{key:"yes",probability:.7},{key:"no",probability:.3}],confidence:{score:.65,basis:"model_ensemble"},uncertainty:{level:"high",explanation:"Model disagreement."}}]}],provenance:{sources:[],data_as_of:"2026-12-14T10:59:00Z"}});
 const next=job("completed","2026-12-14T11:01:00Z",{job_id:"job-b",result:newerResult});
 assert.equal(history.append(next).ok,true);
 const diff=history.compare("request-a");
 assert.equal(diff.ok,true);assert.equal(diff.model.version_changed,true);assert.equal(diff.model.calibration_changed,true);
 const market=diff.fixtures[0].markets[0];
 assert.equal(market.probabilities.find(x=>x.key==="yes").delta,.1);
 assert.equal(market.confidence.delta,.1);
 assert.equal(market.uncertainty.changed,true);
 assert.equal(market.selected_outcome.changed,true);
});
test("comparison never fabricates deltas for missing outcomes or confidence",()=>{
 const history=createForecastHistory();history.append(job("completed","2026-12-14T09:03:00Z"));
 const nextResult=result({result_id:"result-b",forecasts:[{fixture_id:"fx-1",markets:[{market_key:"over_2_5",outcomes:[{key:"yes",probability:.8},{key:"draw",probability:.2}],uncertainty:{level:"unknown",explanation:"No estimate."}}]}]});
 history.append(job("completed","2026-12-14T10:03:00Z",{job_id:"job-b",result:nextResult}));
 const diff=history.compare("request-a"),market=diff.fixtures[0].markets[0];
 assert.equal(market.probabilities.find(x=>x.key==="no").delta,null);
 assert.equal(market.probabilities.find(x=>x.key==="draw").delta,null);
 assert.equal(market.confidence.status,"not_comparable");
 assert.equal(market.probabilities.find(x=>x.key==="yes").delta,.2);
});
test("comparison reports unavailable when fewer than two completed snapshots exist",()=>{
 const history=createForecastHistory();history.append(job("failed","2026-12-14T09:03:00Z"));
 assert.deepEqual(history.compare("request-a"),{ok:false,code:"insufficient_completed_snapshots",available:0});
});
test("history returns defensive copies and cannot mutate stored snapshots",()=>{
 const history=createForecastHistory();history.append(job("completed","2026-12-14T09:03:00Z"));
 const copy=history.list();copy[0].job.result.result_id="tampered";
 assert.equal(history.list()[0].job.result.result_id,"result-a");
});
