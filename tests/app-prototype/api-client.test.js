const test=require("node:test");
const assert=require("node:assert/strict");
const {createApiClient,ROUTE,normalizeBaseUrl}=require("../../app-prototype/api-client.js");
const approvedRequest={submission_enabled:true,fixtures:[{fixture_id:"fixture-1"}]};
const serialized={ok:true,json:JSON.stringify(approvedRequest)};
const validResponse=body=>({valid:body&&body.accepted===true,value:{accepted:true,request_id:"server-generated"}});
function configured(overrides={}){
 const calls=[];
 const client=createApiClient({
  apiContractApproved:true,
  baseUrl:"https://api.example.test",
  getAccessToken:async()=>"short-lived-token",
  serializeRequest:()=>serialized,
  validateResponse:validResponse,
  transport:async request=>{calls.push(request);return {status:202,body:{accepted:true,request_id:"server-generated"}};},
  ...overrides
 });
 return {client,calls};
}
test("base URL must be HTTPS and cannot contain credentials, query or fragment",()=>{
 assert.equal(normalizeBaseUrl("https://api.example.test/v1/"),"https://api.example.test/v1");
 for(const value of ["http://api.example.test","https://user:pass@api.example.test","https://api.example.test?token=x","https://api.example.test#fragment","not a URL"])assert.equal(normalizeBaseUrl(value),null);
});
test("unapproved API contract fails closed before transport",async()=>{
 let called=false;
 const client=createApiClient({apiContractApproved:false,transport:async()=>{called=true;}});
 assert.deepEqual(client.status(),{available:false,code:"api_not_approved"});
 assert.equal((await client.submit(approvedRequest,{submissionApproved:true})).code,"api_not_approved");
 assert.equal(called,false);
});
test("submission requires an explicit gate and an enabled request",async()=>{
 const {client,calls}=configured();
 assert.equal((await client.submit(approvedRequest)).code,"submission_not_approved");
 assert.equal((await client.submit({...approvedRequest,submission_enabled:false},{submissionApproved:true})).code,"submission_not_approved");
 assert.equal(calls.length,0);
});
test("configuration requires injected token, serializer, response validator and transport",()=>{
 const client=createApiClient({apiContractApproved:true,baseUrl:"https://api.example.test"});
 assert.deepEqual(client.status(),{available:false,code:"invalid_configuration"});
});
test("sends bearer token only in Authorization header to fixed route",async()=>{
 const {client,calls}=configured();
 const result=await client.submit(approvedRequest,{submissionApproved:true});
 assert.equal(result.ok,true);
 assert.equal(calls.length,1);
 assert.equal(calls[0].url,"https://api.example.test"+ROUTE);
 assert.equal(calls[0].method,"POST");
 assert.equal(calls[0].headers.Authorization,"Bearer short-lived-token");
 assert.equal(calls[0].headers["Content-Type"],"application/json");
 assert.equal(calls[0].body,serialized.json);
 assert.equal(JSON.stringify(calls[0]).includes("short-lived-token"),true);
});
test("missing and failed token providers do not call transport",async()=>{
 for(const getAccessToken of [async()=>null,async()=>"token\\r\\nX-Injected: yes",async()=>{throw new Error("secret details");}]){
  let called=false;
  const {client}=configured({getAccessToken,transport:async()=>{called=true;}});
  assert.equal((await client.submit(approvedRequest,{submissionApproved:true})).code,"authentication_unavailable");
  assert.equal(called,false);
 }
});
test("serializer rejection and transport failure are normalized",async()=>{
 const rejected=configured({serializeRequest:()=>({ok:false,errors:[{message:"internal"}]})});
 assert.equal((await rejected.client.submit(approvedRequest,{submissionApproved:true})).code,"request_rejected");
 const failed=configured({transport:async()=>{throw new Error("private server detail");}});
 const result=await failed.client.submit(approvedRequest,{submissionApproved:true});
 assert.equal(result.code,"transport_failed");
 assert.equal(result.message.includes("private server detail"),false);
});
test("authentication and server failures map to safe public errors",async()=>{
 for(const [status,code] of [[401,"unauthorized"],[403,"forbidden"],[429,"rate_limited"],[503,"service_unavailable"],[422,"request_rejected"]]){
  const {client}=configured({transport:async()=>({status,code:"untrusted_internal_error",body:{message:"secret"}})});
  assert.equal((await client.submit(approvedRequest,{submissionApproved:true})).code,code);
 }
});
test("malformed or rejected response bodies are not passed through",async()=>{
 for(const body of [null,{message:"raw backend text"},{accepted:false}]){
  const {client}=configured({transport:async()=>({status:200,body})});
  const result=await client.submit(approvedRequest,{submissionApproved:true});
  assert.equal(result.code,"invalid_response");
  assert.equal(result.message.includes("raw backend text"),false);
 }
});
test("client has no implicit fetch/XHR or browser storage dependency",()=>{
 const source=require("node:fs").readFileSync(require.resolve("../../app-prototype/api-client.js"),"utf8");
 const html=require("node:fs").readFileSync(require.resolve("../../app-prototype/index.html"),"utf8");
 assert.doesNotMatch(source,/\bfetch\s*\(|XMLHttpRequest|localStorage|sessionStorage/);
 assert.doesNotMatch(html,/<script[^>]+src=["\']\.\/api-client\.js["\']/);
});
