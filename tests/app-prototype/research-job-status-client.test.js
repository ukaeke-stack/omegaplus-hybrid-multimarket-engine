const test=require("node:test");
const assert=require("node:assert/strict");
const {createResearchJobStatusClient}=require("../../app-prototype/research-job-status-client.js");
const contract=require("../../app-prototype/research-job-response.js");
const accepted={schema_version:"1.0",request_id:"req-1",job_id:"job-1",status:"accepted",created_at:"2026-12-17T10:00:00.000Z",updated_at:"2026-12-17T10:00:00.000Z"};
const processing={...accepted,status:"processing",updated_at:"2026-12-17T10:01:00.000Z"};
function setup(retrieveStatus){return createResearchJobStatusClient({retrieveStatus,validateResponse:contract.validateResponse,validateTransition:contract.validateTransition});}

test("requires an explicitly approved retrieval adapter and validators",()=>{
 assert.throws(()=>createResearchJobStatusClient({validateResponse:contract.validateResponse,validateTransition:contract.validateTransition}),/retrieval adapter/);
 assert.throws(()=>createResearchJobStatusClient({retrieveStatus:async()=>({ok:true,data:accepted}),validateTransition:contract.validateTransition}),/response validator/);
 assert.throws(()=>createResearchJobStatusClient({retrieveStatus:async()=>({ok:true,data:accepted}),validateResponse:contract.validateResponse}),/transition validator/);
});

test("retrieves status only through injected adapter using request and job identity",async()=>{
 const calls=[];
 const client=setup(async input=>{calls.push(input);return {ok:true,data:processing};});
 const result=await client.getStatus({request_id:"req-1",job_id:"job-1",previous:accepted});
 assert.equal(result.ok,true);
 assert.equal(result.data.status,"processing");
 assert.deepEqual(calls.map(({request_id,job_id})=>({request_id,job_id})),[{request_id:"req-1",job_id:"job-1"}]);
});

test("rejects mismatched request or job identity",async()=>{
 const client=setup(async()=>({ok:true,data:{...processing,job_id:"job-other"}}));
 const result=await client.getStatus({request_id:"req-1",job_id:"job-1"});
 assert.equal(result.status,"identity_mismatch");
});

test("rejects invalid response and illegal lifecycle transitions",async()=>{
 const invalid=setup(async()=>({ok:true,data:{...processing,unexpected:true}}));
 assert.equal((await invalid.getStatus({request_id:"req-1",job_id:"job-1"})).status,"invalid_response");
 const illegal=setup(async()=>({ok:true,data:{...accepted,status:"queued",updated_at:"2026-12-17T10:02:00.000Z"}}));
 assert.equal((await illegal.getStatus({request_id:"req-1",job_id:"job-1",previous:processing})).status,"invalid_transition");
});

test("rejects stale earlier responses when a newer retrieval finishes first",async()=>{
 let releaseFirst;
 let calls=0;
 const client=setup(()=>{calls++;if(calls===1)return new Promise(resolve=>{releaseFirst=resolve;});return Promise.resolve({ok:true,data:processing});});
 const first=client.getStatus({request_id:"req-1",job_id:"job-1"});
 const second=await client.getStatus({request_id:"req-1",job_id:"job-1"});
 assert.equal(second.ok,true);
 releaseFirst({ok:true,data:accepted});
 assert.equal((await first).status,"stale_response");
});

test("supports explicit invalidation of an in-flight retrieval",async()=>{
 let release;
 const client=setup(()=>new Promise(resolve=>{release=resolve;}));
 const pending=client.getStatus({request_id:"req-1",job_id:"job-1"});
 client.invalidate({request_id:"req-1",job_id:"job-1"});
 release({ok:true,data:accepted});
 assert.equal((await pending).status,"stale_response");
 assert.deepEqual(client.invalidate({request_id:"",job_id:"job-1"}),{ok:false,status:"invalid_identity"});
});

test("normalizes timeout and transport failures without exposing exception text",async()=>{
 const timeout=setup(async()=>{const error=new Error("private detail");error.code="timeout";throw error;});
 assert.equal((await timeout.getStatus({request_id:"req-1",job_id:"job-1"})).status,"timeout");
 const network=setup(async()=>{throw new Error("token leaked");});
 const result=await network.getStatus({request_id:"req-1",job_id:"job-1"});
 assert.equal(result.status,"network_error");
 assert.equal(JSON.stringify(result).includes("token leaked"),false);
});

test("normalizes adapter error envelopes and refuses malformed identities before retrieval",async()=>{
 let calls=0;
 const client=setup(async()=>{calls++;return {ok:false,error:{code:"forbidden",message:"private"}};});
 assert.equal((await client.getStatus({request_id:"req-1",job_id:"job-1"})).status,"forbidden");
 assert.equal((await client.getStatus({request_id:"",job_id:"job-1"})).status,"invalid_identity");
 assert.equal(calls,1);
});

test("honours an already-aborted caller signal without invoking the adapter",async()=>{
 let calls=0;
 const client=setup(async()=>{calls++;return {ok:true,data:accepted};});
 const controller=new AbortController();controller.abort();
 assert.equal((await client.getStatus({request_id:"req-1",job_id:"job-1",signal:controller.signal})).status,"cancelled");
 assert.equal(calls,0);
});

test("module has no assumed endpoint, direct network call or polling timer",()=>{
 const fs=require("node:fs"),source=fs.readFileSync(require.resolve("../../app-prototype/research-job-status-client.js"),"utf8");
 assert.doesNotMatch(source,/fetch\s*\(|XMLHttpRequest|setTimeout|setInterval|\/v1\//);
});


test("keeps delimiter-containing request and job identities isolated",async()=>{
 let releaseFirst,calls=0;
 const client=setup(()=>{calls++;if(calls===1)return new Promise(resolve=>{releaseFirst=resolve;});return Promise.resolve({ok:true,data:{...accepted,request_id:"a",job_id:"b::c"}});});
 const first=client.getStatus({request_id:"a::b",job_id:"c"});
 const second=await client.getStatus({request_id:"a",job_id:"b::c"});
 assert.equal(second.ok,true);
 releaseFirst({ok:true,data:{...accepted,request_id:"a::b",job_id:"c"}});
 assert.equal((await first).ok,true);
});

 
test("isolates identical request and job IDs across authenticated account scopes",async()=>{
 let releaseA;
 const calls=[];
 const client=setup(input=>{
  calls.push(input.account_scope_id);
  const scopedData={...accepted,request_id:input.request_id,job_id:input.job_id};
  if(input.account_scope_id==="account-a")return new Promise(resolve=>{releaseA=resolve;});
  return Promise.resolve({ok:true,data:scopedData});
 });
 const a=client.getStatus({request_id:"same-request",job_id:"same-job",account_scope_id:"account-a"});
 const b=await client.getStatus({request_id:"same-request",job_id:"same-job",account_scope_id:"account-b"});
 releaseA({ok:true,data:{...accepted,request_id:"same-request",job_id:"same-job"}});
 assert.equal(b.ok,true);
 assert.equal((await a).ok,true);
 assert.deepEqual(calls,["account-a","account-b"]);
});

test("invalidating one account scope does not invalidate another scope",async()=>{
 let releaseA;
 const client=setup(input=>input.account_scope_id==="account-a"
  ?new Promise(resolve=>{releaseA=resolve;})
  :Promise.resolve({ok:true,data:{...accepted,request_id:"same-request",job_id:"same-job"}}));
 const a=client.getStatus({request_id:"same-request",job_id:"same-job",account_scope_id:"account-a"});
 const b=await client.getStatus({request_id:"same-request",job_id:"same-job",account_scope_id:"account-b"});
 client.invalidate({request_id:"same-request",job_id:"same-job",account_scope_id:"account-a"});
 releaseA({ok:true,data:accepted});
 assert.equal((await a).status,"stale_response");
 assert.equal(b.ok,true);
});
