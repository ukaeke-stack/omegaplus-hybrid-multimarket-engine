const test=require("node:test");
const assert=require("node:assert/strict");
const {STATES,createSessionManager}=require("../../app-prototype/auth-session-contract.js");
test("starts anonymous and exposes no token in snapshots",()=>{
 const manager=createSessionManager({now:()=>1000});
 assert.deepEqual(manager.snapshot(),{state:STATES.ANONYMOUS,generation:0,subject:null,roles:[],expiresAt:null,authenticated:false});
});
test("establishes a validated in-memory session without exposing its token",()=>{
 const manager=createSessionManager({now:()=>1000});
 const result=manager.establish({accessToken:"opaque.short_lived-token",subject:"user-42",roles:["analyst"],expiresAt:5000});
 assert.equal(result.ok,true);
 assert.equal(result.session.state,STATES.AUTHENTICATED);
 assert.equal(result.session.subject,"user-42");
 assert.deepEqual(result.session.roles,["analyst"]);
 assert.equal(JSON.stringify(result.session).includes("opaque.short_lived-token"),false);
 assert.equal(manager.accessToken(),"opaque.short_lived-token");
});
test("rejects malformed, unsafe or already expired session data",()=>{
 const manager=createSessionManager({now:()=>1000});
 const base={accessToken:"valid.token",subject:"user",roles:[],expiresAt:5000};
 for(const patch of [{accessToken:"bad token"},{accessToken:"x\\r\\nInjected: yes"},{subject:""},{expiresAt:1000},{roles:"admin"},{roles:["admin\\n"]}])
  assert.deepEqual(manager.establish({...base,...patch}),{ok:false,code:"invalid_session"});
 assert.equal(manager.snapshot().state,STATES.ANONYMOUS);
});
test("expiry clears the token and moves session to expired",()=>{
 let clock=1000;
 const manager=createSessionManager({now:()=>clock});
 manager.establish({accessToken:"valid.token",subject:"user",roles:[],expiresAt:2000});
 clock=2000;
 assert.equal(manager.accessToken(),null);
 assert.equal(manager.snapshot().state,STATES.EXPIRED);
 assert.equal(manager.snapshot().authenticated,false);
});
test("logout and revocation clear credentials and invalidate previous generation",()=>{
 const manager=createSessionManager({now:()=>1000});
 manager.establish({accessToken:"valid.token",subject:"user",roles:["admin"],expiresAt:5000});
 const before=manager.snapshot().generation;
 manager.logout();
 assert.equal(manager.accessToken(),null);
 assert.equal(manager.snapshot().state,STATES.ANONYMOUS);
 assert.ok(manager.snapshot().generation>before);
 manager.establish({accessToken:"valid.token",subject:"user",roles:[],expiresAt:5000});
 manager.revoke();
 assert.equal(manager.accessToken(),null);
 assert.equal(manager.snapshot().state,STATES.REVOKED);
});
test("role checks are local UI hints and deny missing roles",()=>{
 const manager=createSessionManager({now:()=>1000});
 assert.equal(manager.authorize("admin"),false);
 manager.establish({accessToken:"valid.token",subject:"user",roles:["analyst"],expiresAt:5000});
 assert.equal(manager.authorize("analyst"),true);
 assert.equal(manager.authorize("admin"),false);
 assert.equal(manager.authorize(),true);
});
test("module has no network or browser persistence dependency",()=>{
 const fs=require("node:fs");
 const source=fs.readFileSync(require.resolve("../../app-prototype/auth-session-contract.js"),"utf8");
 assert.doesNotMatch(source,/\bfetch\s*\(|XMLHttpRequest|localStorage|sessionStorage|document\./);
});
