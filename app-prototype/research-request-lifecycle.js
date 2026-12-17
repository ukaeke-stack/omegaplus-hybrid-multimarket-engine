(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaResearchLifecycle=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const TRANSITIONS=Object.freeze({
  draft:["validated","rejected","cancelled"],
  validated:["prepared","rejected","cancelled"],
  prepared:["cancelled"],
  rejected:["cancelled"],
  cancelled:[]
 });
 function stableFingerprint(value){return JSON.stringify(value);}
 function clone(value){return JSON.parse(JSON.stringify(value));}
 function createResearchRequestLifecycle(options){
  const config=options||{},validator=config.validator,serializer=config.serializer;
  const repository=config.repository||{save(){},get(){return null},list(){return []}};
  const idFactory=config.idFactory||(()=>{throw new Error("An explicit ID factory is required.");});
  const clock=config.clock||(()=>new Date().toISOString());
  function persist(record){repository.save(clone(record));return record;}
  function event(record,type,details){
   record.events.push({event_id:idFactory(),type,at:clock(),details:details||{}});
  }
  function transition(record,next,details){
   if(!(TRANSITIONS[record.status]||[]).includes(next)){
    return {ok:false,error:{code:"invalid_state_transition",from:record.status,to:next}};
   }
   record.status=next;event(record,"state_changed",{to:next,...(details||{})});persist(record);
   return {ok:true,record:clone(record)};
  }
  function create(request){
   if(!validator||!serializer)throw new Error("Validator and serializer dependencies are required.");
   const fingerprint=stableFingerprint(request);
   const prior=repository.list().find(item=>item.fingerprint===fingerprint&&item.status!=="cancelled");
   if(prior)return {ok:true,created:false,record:clone(prior)};
   const timestamp=clock();
   const record={request_id:idFactory(),correlation_id:idFactory(),status:"draft",fingerprint,created_at:timestamp,updated_at:timestamp,request:clone(request),prepared:null,errors:[],events:[]};
   event(record,"created",{});
   persist(record);
   return {ok:true,created:true,record:clone(record)};
  }
  function validate(requestId){
   const record=repository.get(requestId);
   if(!record)return {ok:false,error:{code:"request_not_found"}};
   if(record.status==="validated"||record.status==="prepared")return {ok:true,record:clone(record),idempotent:true};
   if(record.status!=="draft")return {ok:false,error:{code:"invalid_state_transition",from:record.status,to:"validated"}};
   const result=validator(record.request);
   if(!result.valid){
    record.errors=result.errors.slice();record.updated_at=clock();
    transition(record,"rejected",{error_count:record.errors.length});
    return {ok:false,record:clone(record),errors:record.errors.slice(),error:{code:"request_validation_failed"}};
   }
   record.updated_at=clock();return transition(record,"validated");
  }
  function prepare(requestId){
   const record=repository.get(requestId);
   if(!record)return {ok:false,error:{code:"request_not_found"}};
   if(record.status==="prepared")return {ok:true,record:clone(record),idempotent:true};
   if(record.status==="draft"){
    const checked=validate(requestId);if(!checked.ok)return checked;
   }
   const current=repository.get(requestId);
   if(current.status!=="validated")return {ok:false,error:{code:"invalid_state_transition",from:current.status,to:"prepared"}};
   const result=serializer(current.request,validator);
   if(!result.ok){
    current.errors=result.errors.slice();current.updated_at=clock();
    const moved=transition(current,"rejected",{error_count:current.errors.length});
    return {...moved,errors:current.errors.slice()};
   }
   current.prepared={status:"prepared_not_submitted",submitted:false,content_type:result.contentType,body:result.json};
   current.updated_at=clock();
   return transition(current,"prepared");
  }
  function cancel(requestId){
   const record=repository.get(requestId);
   if(!record)return {ok:false,error:{code:"request_not_found"}};
   record.updated_at=clock();return transition(record,"cancelled");
  }
  function submit(requestId){
   const record=repository.get(requestId);
   if(!record)return {ok:false,error:{code:"request_not_found"}};
   return {ok:false,error:{code:"submission_disabled",status:record.status,submitted:false}};
  }
  return Object.freeze({create,validate,prepare,cancel,submit,get:id=>{const r=repository.get(id);return r?clone(r):null;},list:()=>repository.list().map(clone)});
 }
 function createAccountScopedRepository(repository,accountScopeId){
  if(!repository||typeof repository.save!=="function"||typeof repository.get!=="function"||typeof repository.list!=="function")throw new Error("A compatible request repository is required.");
  if(typeof accountScopeId!=="string"||!accountScopeId.trim())throw new Error("An authenticated account scope is required.");
  const scope=accountScopeId.trim();
  const storageId=id=>JSON.stringify([scope,id]);
  function restore(record){if(!record||record.account_scope_id!==scope)return null;const copy=clone(record);copy.request_id=copy.original_request_id;delete copy.original_request_id;return copy;}
  return Object.freeze({
   save(record){
    if(!record||typeof record!=="object"||Array.isArray(record)||typeof record.request_id!=="string"||!record.request_id)throw new Error("A valid request record is required.");
    if(record.account_scope_id!==undefined&&record.account_scope_id!==scope)throw new Error("Request record belongs to a different account scope.");
    repository.save({...clone(record),request_id:storageId(record.request_id),original_request_id:record.request_id,account_scope_id:scope});
   },
   get(id){return restore(repository.get(storageId(id)));},
   list(){return repository.list().map(restore).filter(Boolean);}
  });
 }
 function createMemoryRepository(){
  const records=new Map();
  return Object.freeze({save(record){records.set(record.request_id,clone(record));},get(id){const value=records.get(id);return value?clone(value):null;},list(){return [...records.values()].map(clone);}});
 }
 function createStorageRepository(storage,key){
  if(!storage||typeof storage.getItem!=="function"||typeof storage.setItem!=="function")throw new Error("A compatible storage adapter is required.");
  const storageKey=key||"omegaplus.request-lifecycle.v1";
  function read(){const raw=storage.getItem(storageKey);if(!raw)return [];const parsed=JSON.parse(raw);if(!Array.isArray(parsed))throw new Error("Stored request lifecycle data is malformed.");return parsed;}
  function write(records){storage.setItem(storageKey,JSON.stringify(records));}
  return Object.freeze({
   save(record){const records=read(),index=records.findIndex(item=>item.request_id===record.request_id);if(index<0)records.push(clone(record));else records[index]=clone(record);write(records);},
   get(id){const item=read().find(record=>record.request_id===id);return item?clone(item):null;},
   list(){return read().map(clone);}
  });
 }
 return Object.freeze({TRANSITIONS,createResearchRequestLifecycle,createMemoryRepository,createStorageRepository,createAccountScopedRepository});
});
