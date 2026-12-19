(function(root,factory){
 const api=factory();
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaPredictionRecordLedger=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const isObject=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const clone=v=>JSON.parse(JSON.stringify(v));
 const iso=v=>{
  if(typeof v!=="string"||!/^\\d{4}-\\d{2}-\\d{2}T(?:[01]\\d|2[0-3]):[0-5]\\d:[0-5]\\d(?:\\.\\d{1,9})?(?:Z|[+-](?:0\\d|1[0-4]):[0-5]\\d)$/.test(v))return false;
  const [year,month,day]=v.slice(0,10).split("-").map(Number);
  const days=new Date(Date.UTC(year,month,0)).getUTCDate();
  return month>=1&&month<=12&&day>=1&&day<=days&&Number.isFinite(Date.parse(v));
 };
 function validateEvidence(items){
  return Array.isArray(items)&&items.length>0&&items.every(item=>isObject(item)&&typeof item.source==="string"&&item.source.trim()&&typeof item.reference==="string"&&item.reference.trim()&&iso(item.captured_at));
 }
 function createPredictionRecordLedger(options){
  const config=options||{},repository=config.repository;
  const idFactory=config.idFactory,clock=config.clock||(()=>new Date().toISOString());
  if(!repository||typeof repository.append!=="function"||typeof repository.get!=="function"||typeof repository.list!=="function")throw new Error("An append-only ledger repository is required.");
  if(typeof idFactory!=="function")throw new Error("An explicit ID factory is required.");
  function append(event){
   const saved=repository.append(clone(event));
   return {ok:true,event:clone(saved||event)};
  }
  function publish(input){
   if(!isObject(input))return {ok:false,error:{code:"invalid_record"}};
   const required=["fixture_id","competition","home_team","away_team","kickoff_at","market","selection"];
   const errors=required.filter(k=>typeof input[k]!=="string"||!input[k].trim()).map(k=>"missing_"+k);
   if(!iso(input.kickoff_at))errors.push("invalid_kickoff_at");
   if(!Number.isFinite(input.confidence)||input.confidence<0||input.confidence>100)errors.push("invalid_confidence");
   if(!validateEvidence(input.evidence))errors.push("invalid_publication_evidence");
   if(errors.length)return {ok:false,error:{code:"invalid_publication",details:errors}};
   const publishedAt=clock();
   if(!iso(publishedAt))throw new Error("Clock must return an ISO timestamp.");
   const eventId=idFactory(),recordId=idFactory();
   if(typeof eventId!=="string"||!eventId.trim()||typeof recordId!=="string"||!recordId.trim()||eventId===recordId) return {ok:false,error:{code:"invalid_generated_identity"}};
   const existing=repository.list();
   if(existing.some(event=>event.event_id===eventId)||existing.some(event=>event.record_id===recordId))return {ok:false,error:{code:"duplicate_generated_identity"}};
   const record={
    event_id:eventId,event_type:"selection_published",record_id:recordId,
    fixture_id:input.fixture_id.trim(),competition:input.competition.trim(),
    home_team:input.home_team.trim(),away_team:input.away_team.trim(),
    kickoff_at:input.kickoff_at,market:input.market.trim(),selection:input.selection.trim(),
    confidence:input.confidence,published_at:publishedAt,
    evidence:clone(input.evidence),model_version:typeof input.model_version==="string"?input.model_version:null,
    source_snapshot:isObject(input.source_snapshot)?clone(input.source_snapshot):null
   };
   return append(record);
  }
  function settle(input){
   if(!isObject(input)||typeof input.record_id!=="string"||!input.record_id.trim())return {ok:false,error:{code:"invalid_settlement_reference"}};
   const original=repository.list().find(e=>e.event_type==="selection_published"&&e.record_id===input.record_id);
   if(!original)return {ok:false,error:{code:"published_selection_not_found"}};
   const previous=repository.list().filter(e=>e.event_type==="selection_settled"&&e.record_id===input.record_id);
   const supersedes=input.supersedes_event_id;
   const latestPrevious=previous.length?previous[previous.length-1]:null;
   if(latestPrevious&&latestPrevious.event_id!==supersedes)return {ok:false,error:{code:"settlement_already_exists"}};
   if(supersedes&&(!latestPrevious||latestPrevious.event_id!==supersedes))return {ok:false,error:{code:"superseded_settlement_not_latest"}};
   if(supersedes&&(typeof input.correction_reason!=="string"||!input.correction_reason.trim()))return {ok:false,error:{code:"correction_reason_required"}};
   if(!Number.isInteger(input.home_score)||input.home_score<0||!Number.isInteger(input.away_score)||input.away_score<0)return {ok:false,error:{code:"invalid_final_score"}};
   if(!["won","lost","void"].includes(input.outcome))return {ok:false,error:{code:"invalid_settlement_outcome"}};
   if((original.market==="over_2_5"||original.selection.toLowerCase().includes("over 2.5"))&&input.outcome!=="void"){
    const expected=input.home_score+input.away_score>2?"won":"lost";
    if(input.outcome!==expected)return {ok:false,error:{code:"settlement_outcome_score_mismatch",expected}};
   }
   if(!validateEvidence(input.evidence))return {ok:false,error:{code:"invalid_settlement_evidence"}};
   const settledAt=clock();
   if(!iso(settledAt))throw new Error("Clock must return an ISO timestamp.");
   const eventId=idFactory();
   if(typeof eventId!=="string"||!eventId.trim()||repository.list().some(event=>event.event_id===eventId))return {ok:false,error:{code:"duplicate_generated_identity"}};
   return append({
    event_id:eventId,event_type:"selection_settled",record_id:original.record_id,
    fixture_id:original.fixture_id,home_score:input.home_score,away_score:input.away_score,
    outcome:input.outcome,settled_at:settledAt,evidence:clone(input.evidence),
    supersedes_event_id:supersedes||null,correction_reason:supersedes?input.correction_reason.trim():null
   });
  }
  function get(recordId){
   const events=repository.list().filter(e=>e.record_id===recordId);
   const publication=events.find(e=>e.event_type==="selection_published");
   if(!publication)return null;
   const settlements=events.filter(e=>e.event_type==="selection_settled");
   const latest=settlements.length?settlements[settlements.length-1]:null;
   return {publication:clone(publication),settlement:latest?clone(latest):null,history:clone(events)};
  }
  return Object.freeze({publish,settle,get,list:()=>repository.list().map(clone)});
 }
 function createStorageRepository(storage,key){
  if(!storage||typeof storage.getItem!=="function"||typeof storage.setItem!=="function")throw new Error("A compatible storage adapter is required.");
  if(typeof key!=="string"||!key.trim())throw new Error("A non-empty storage key is required.");
  const version=1;
  function read(){
   const raw=storage.getItem(key);
   if(raw===null)return [];
   let envelope;
   try{envelope=JSON.parse(raw);}catch(_){throw new Error("Stored prediction ledger data is malformed.");}
   if(!isObject(envelope)||envelope.schema_version!==version||!Array.isArray(envelope.events))throw new Error("Stored prediction ledger envelope is unsupported.");
   const ids=new Set(),publications=new Map(),settlements=new Map();
   for(const event of envelope.events){
    if(!isObject(event)||typeof event.event_id!=="string"||!event.event_id.trim()||typeof event.record_id!=="string"||!event.record_id.trim())throw new Error("Stored prediction ledger contains invalid events.");
    if(ids.has(event.event_id))throw new Error("Stored prediction ledger contains duplicate event IDs.");
    ids.add(event.event_id);
    if(event.event_type==="selection_published"){
     const required=["fixture_id","competition","home_team","away_team","market","selection"];
     if(required.some(key=>typeof event[key]!=="string"||!event[key].trim())||!iso(event.kickoff_at)||!iso(event.published_at)||!Number.isFinite(event.confidence)||event.confidence<0||event.confidence>100||!validateEvidence(event.evidence)||publications.has(event.record_id))throw new Error("Stored prediction ledger contains an invalid publication event.");
     publications.set(event.record_id,event);
     settlements.set(event.record_id,[]);
    }else if(event.event_type==="selection_settled"){
     const publication=publications.get(event.record_id);
     const history=settlements.get(event.record_id);
     const prior=history&&history.length?history[history.length-1]:null;
     const correction=event.supersedes_event_id;
     const validCorrection=prior
      ? correction===prior.event_id&&typeof event.correction_reason==="string"&&!!event.correction_reason.trim()
      : correction===null&&event.correction_reason===null;
     const isOver25=publication&&(publication.market==="over_2_5"||publication.selection.toLowerCase().includes("over 2.5"));
     const expectedOutcome=isOver25?(event.home_score+event.away_score>2?"won":"lost"):null;
     const outcomeMatches=expectedOutcome===null||event.outcome==="void"||event.outcome===expectedOutcome;
     if(!publication||event.fixture_id!==publication.fixture_id||!iso(event.settled_at)||!Number.isInteger(event.home_score)||event.home_score<0||!Number.isInteger(event.away_score)||event.away_score<0||!["won","lost","void"].includes(event.outcome)||!outcomeMatches||!validateEvidence(event.evidence)||!validCorrection)throw new Error("Stored prediction ledger contains an invalid settlement event.");
     history.push(event);
    }else throw new Error("Stored prediction ledger contains an unsupported event type.");
   }
   return envelope.events;
  }
  return Object.freeze({
   append(event){
    const events=read();
    if(!isObject(event)||typeof event.event_id!=="string"||!event.event_id.trim())throw new Error("A valid ledger event identity is required.");
    if(events.some(item=>item.event_id===event.event_id))throw new Error("Duplicate ledger event ID.");
    const saved=clone(event),candidate=events.concat([saved]);
    const serialized=JSON.stringify({schema_version:version,events:candidate});
    const validationStorage={getItem:()=>serialized,setItem(){}};
    createStorageRepository(validationStorage,"validation").list();
    storage.setItem(key,serialized);
    return clone(saved);
   },
   get(id){const event=read().find(item=>item.event_id===id);return event?clone(event):null;},
   list(){return read().map(clone);}
  });
 }
 function createMemoryRepository(){
  const events=[];
  return Object.freeze({
   append(event){
    if(events.some(item=>item.event_id===event.event_id))throw new Error("Duplicate ledger event ID.");
    const stored=clone(event);events.push(stored);return clone(stored);
   },
   get(id){const item=events.find(e=>e.event_id===id);return item?clone(item):null;},
   list(){return events.map(clone);}
  });
 }
 return Object.freeze({createPredictionRecordLedger,createMemoryRepository,createStorageRepository,validateEvidence});
});
