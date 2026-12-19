const test=require("node:test");
const assert=require("node:assert/strict");
const {createResearchJobStatusController}=require("../../app-prototype/research-job-status-controller.js");
const accepted={schema_version:"1.0",request_id:"req-1",job_id:"job-1",status:"accepted",created_at:"2026-12-17T10:00:00.000Z",updated_at:"2026-12-17T10:00:00.000Z"};
const processing={...accepted,status:"processing",updated_at:"2026-12-17T10:01:00.000Z"};

test("starts unconfigured without attempting provider access",async()=>{
 let calls=0;
 const controller=createResearchJobStatusController({onChange:()=>{}});
 assert.equal(controller.getState().phase,"unconfigured");
 const result=await controller.retrieve({request_id:"req-1",job_id:"job-1"});
 assert.equal(result.phase,"blocked");
 assert.equal(result.status,"provider_adapter_unconfigured");
 assert.equal(calls,0);
});

test("rejects invalid identity before invoking the client",async()=>{
 let calls=0;
 const controller=createResearchJobStatusController({client:{getStatus:async()=>{calls++;return {ok:true,data:accepted};}}});
 const result=await controller.retrieve({request_id:" ",job_id:"job-1"});
 assert.equal(result.status,"invalid_identity");
 assert.equal(calls,0);
});

test("publishes only a validated client result and retains it for the same job",async()=>{
 const calls=[],states=[];
 const client={getStatus:async input=>{calls.push(input);return {ok:true,status:"retrieved",data:calls.length===1?accepted:processing};}};
 const controller=createResearchJobStatusController({client,onChange:state=>states.push(state)});
 assert.equal((await controller.retrieve({request_id:"req-1",job_id:"job-1"})).phase,"ready");
 assert.equal((await controller.retrieve({request_id:"req-1",job_id:"job-1"})).data.status,"processing");
 assert.equal(calls[1].previous,accepted);
 assert.equal(states.some(state=>state.phase==="loading"),true);
});

test("does not carry a previous job observation across identities",async()=>{
 const calls=[];
 const client={getStatus:async input=>{calls.push(input);return {ok:true,status:"retrieved",data:{...accepted,request_id:input.request_id,job_id:input.job_id}};}};
 const controller=createResearchJobStatusController({client});
 await controller.retrieve({request_id:"req-1",job_id:"job-1"});
 await controller.retrieve({request_id:"req-2",job_id:"job-2"});
 assert.equal(calls[1].previous,null);
});

test("suppresses an older retrieval that finishes after a newer one",async()=>{
 let releaseFirst,calls=0;
 const client={getStatus:()=>{calls++;if(calls===1)return new Promise(resolve=>{releaseFirst=resolve;});return Promise.resolve({ok:true,status:"retrieved",data:processing});}};
 const controller=createResearchJobStatusController({client});
 const first=controller.retrieve({request_id:"req-1",job_id:"job-1"});
 const second=await controller.retrieve({request_id:"req-1",job_id:"job-1"});
 releaseFirst({ok:true,status:"retrieved",data:accepted});
 assert.equal((await first).status,"stale_response");
 assert.equal(controller.getState().data.status,second.data.status);
});

test("invalidating a request cancels its pending presentation update",async()=>{
 let release,invalidated;
 const client={getStatus:()=>new Promise(resolve=>{release=resolve;}),invalidate:identity=>{invalidated=identity;return {ok:true};}};
 const controller=createResearchJobStatusController({client});
 const pending=controller.retrieve({request_id:"req-1",job_id:"job-1"});
 controller.invalidate({request_id:"req-1",job_id:"job-1"});
 release({ok:true,status:"retrieved",data:accepted});
 assert.deepEqual(invalidated,{request_id:"req-1",job_id:"job-1",account_scope_id:"default"});
 assert.equal((await pending).status,"stale_response");
 assert.equal(controller.getState().phase,"cancelled");
});

test("normalizes unexpected client exceptions without leaking details",async()=>{
 const controller=createResearchJobStatusController({client:{getStatus:async()=>{throw new Error("private token detail");}}});
 const result=await controller.retrieve({request_id:"req-1",job_id:"job-1"});
 assert.equal(result.status,"network_error");
 assert.equal(JSON.stringify(result).includes("private token detail"),false);
});

test("controller has no direct network or timer dependencies",()=>{
 const fs=require("node:fs"),source=fs.readFileSync(require.resolve("../../app-prototype/research-job-status-controller.js"),"utf8");
 assert.doesNotMatch(source,/\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|setTimeout|setInterval/);
});


test("does not reuse a prior observation when delimiter-containing identities differ",async()=>{
 const calls=[];
 const client={getStatus:async input=>{calls.push(input);return {ok:true,status:"retrieved",data:{...accepted,request_id:input.request_id,job_id:input.job_id}};}};
 const controller=createResearchJobStatusController({client});
 await controller.retrieve({request_id:"a::b",job_id:"c"});
 await controller.retrieve({request_id:"a",job_id:"b::c"});
 assert.equal(calls[1].previous,null);
});

 
test("passes the authenticated account scope to retrieval and invalidation",async()=>{
 const calls=[],invalidations=[];
 const client={
  getStatus:async input=>{
   calls.push(input.account_scope_id);
   return {ok:true,status:"retrieved",data:{...accepted,request_id:input.request_id,job_id:input.job_id}};
  },
  invalidate:identity=>invalidations.push(identity.account_scope_id)
 };
 const controller=createResearchJobStatusController({client,accountScopeId:"session-account-a"});
 await controller.retrieve({request_id:"req-1",job_id:"job-1"});
 controller.invalidate({request_id:"req-1",job_id:"job-1"});
 assert.deepEqual(calls,["session-account-a"]);
 assert.deepEqual(invalidations,["session-account-a"]);
});

test("does not reuse observations between separate account-scoped controllers",async()=>{
 const calls=[];
 const makeClient=scope=>({getStatus:async input=>{
  calls.push({scope,previous:input.previous,accountScope:input.account_scope_id});
  return {ok:true,status:"retrieved",data:{...accepted,request_id:input.request_id,job_id:input.job_id}};
 }});
 const a=createResearchJobStatusController({client:makeClient("a"),accountScopeId:"account-a"});
 const b=createResearchJobStatusController({client:makeClient("b"),accountScopeId:"account-b"});
 await a.retrieve({request_id:"same-request",job_id:"same-job"});
 await b.retrieve({request_id:"same-request",job_id:"same-job"});
 assert.equal(calls[0].previous,null);
 assert.equal(calls[1].previous,null);
 assert.deepEqual(calls.map(call=>call.accountScope),["account-a","account-b"]);
});
