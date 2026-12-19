const test=require("node:test");
const assert=require("node:assert/strict");
const {createResearchApiClient}=require("../../app-prototype/research-api-client.js");
const {validateResponse}=require("../../app-prototype/research-job-response.js");
const validResponse={schema_version:"1.0",request_id:"req-test",job_id:"job-test",status:"accepted",created_at:"2026-12-14T10:00:00.000Z",updated_at:"2026-12-14T10:00:00.000Z"};
const validRequest={schema_version:"omegaplus.research-set.v1",submission_enabled:true,fixtures:[]};
function setup(overrides={}){const calls=[];const client=createResearchApiClient({baseUrl:"https://api.example.test",tokenProvider:async()=>"short-lived-token",transport:async request=>{calls.push(request);return {status:202,data:validResponse};},validateResponse,...overrides});return {client,calls};}

test("requires an HTTPS base URL without embedded credentials or query data",()=>{
 assert.throws(()=>createResearchApiClient({baseUrl:"http://api.example.test",transport:async()=>({status:200,data:{}}),tokenProvider:async()=>"x"}),/HTTPS/);
 assert.throws(()=>createResearchApiClient({baseUrl:"https://user:pass@api.example.test",transport:async()=>({status:200,data:{}}),tokenProvider:async()=>"x"}),/credentials/);
 assert.throws(()=>createResearchApiClient({baseUrl:"https://api.example.test?token=x",transport:async()=>({status:200,data:{}}),tokenProvider:async()=>"x"}),/query/);
});

test("requires an explicit transport and token provider; never supplies implicit fetch",()=>{
 assert.throws(()=>createResearchApiClient({baseUrl:"https://api.example.test",tokenProvider:async()=>"x"}),/transport adapter/);
 assert.throws(()=>createResearchApiClient({baseUrl:"https://api.example.test",transport:async()=>({status:200,data:{}})}),/token provider/);
});

test("prototype export cannot be submitted without explicit future API approval",async()=>{
 const {client,calls}=setup();
 const result=await client.createResearchRequest({...validRequest,submission_enabled:false});
 assert.equal(result.status,"submission_not_authorized");
 assert.equal(calls.length,0);
});

test("sends approved requests only through injected transport with bearer token in request header",async()=>{
 const {client,calls}=setup();
 const result=await client.createResearchRequest(validRequest);
 assert.equal(result.ok,true);
 assert.equal(calls.length,1);
 assert.equal(calls[0].url,"https://api.example.test/v1/research-requests");
 assert.equal(calls[0].method,"POST");
 assert.equal(calls[0].headers.Authorization,"Bearer short-lived-token");
 assert.equal(calls[0].headers["Content-Type"],"application/json; charset=utf-8");
 assert.deepEqual(JSON.parse(calls[0].body),validRequest);
 assert.deepEqual(result.data,validResponse);
});

test("does not call transport when token is missing or token provider fails",async()=>{
 let calls=0;
 const missing=setup({tokenProvider:async()=>null,transport:async()=>{calls++;return {status:202,data:{}};}});
 assert.equal((await missing.client.createResearchRequest(validRequest)).status,"unauthenticated");
 const failed=setup({tokenProvider:async()=>{throw new Error("secret detail");},transport:async()=>{calls++;return {status:202,data:{}};}});
 assert.equal((await failed.client.createResearchRequest(validRequest)).status,"authentication_unavailable");
 assert.equal(calls,0);
});

test("rejects malformed bearer tokens before calling transport",async()=>{
 for(const token of ["bad token","token\r\nX-Injected: yes","token:with:colon","token\u00a0space"]){
  let calls=0;
  const {client}=setup({tokenProvider:async()=>token,transport:async()=>{calls++;return {status:202,data:{}};}});
  const result=await client.createResearchRequest(validRequest);
  assert.equal(result.status,"authentication_unavailable");
  assert.equal(calls,0);
 }
});

test("sanitizes transport exceptions without leaking exception messages or bearer tokens",async()=>{
 const {client}=setup({transport:async()=>{throw new Error("short-lived-token leaked");}});
 const result=await client.createResearchRequest(validRequest);
 assert.equal(result.error.code,"network_error");
 assert.equal(JSON.stringify(result).includes("short-lived-token"),false);
});

test("rejects response envelopes that fail the research-job contract",async()=>{
 for(const data of [{request_id:"req-test",status:"accepted"}, {...validResponse,job_id:""}, {...validResponse,status:"completed"}]){
  const {client}=setup({transport:async()=>({status:202,data})});
  const result=await client.createResearchRequest(validRequest);
  assert.equal(result.status,"invalid_api_response");
 }
});

test("normalizes unsafe API error codes and rejects malformed response envelopes",async()=>{
 const denied=setup({transport:async()=>({status:401,error:{code:"database_password",message:"do not reveal"}})});
 const result=await denied.client.createResearchRequest(validRequest);
 assert.equal(result.error.code,"request_failed");
 const malformed=setup({transport:async()=>({status:200,data:[]})});
 assert.equal((await malformed.client.createResearchRequest(validRequest)).status,"invalid_api_response");
});

test("contains no direct browser network call and remains unwired from the prototype shell",()=>{
 const fs=require("node:fs"),path=require("node:path");
 const clientSource=fs.readFileSync(path.resolve(__dirname,"../../app-prototype/research-api-client.js"),"utf8");
 const html=fs.readFileSync(path.resolve(__dirname,"../../app-prototype/index.html"),"utf8");
 assert.doesNotMatch(clientSource,/\bfetch\s*\(/);
 assert.doesNotMatch(html,/research-api-client\.js/);
});
