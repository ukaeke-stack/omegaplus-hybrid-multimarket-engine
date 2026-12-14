/* APP-25: compare model evaluations only on an identical fixture+market cohort. */
(function(root,factory){const api=factory();if(typeof module==="object"&&module.exports)module.exports=api;if(root)root.OmegaForecastModelComparison=api;})(typeof globalThis!=="undefined"?globalThis:this,function(){
 "use strict";
 const keyOf=r=>JSON.stringify([r.fixture_id,r.market_key]);
 const modelOf=r=>JSON.stringify([r.forecast.model.name,r.forecast.model.version]);
 const modelLabel=r=>r.forecast.model.name+" · "+r.forecast.model.version;
 const validRecord=r=>r&&r.forecast&&r.forecast.model&&r.metrics&&typeof r.fixture_id==="string"&&r.fixture_id.trim().length>0&&typeof r.market_key==="string"&&r.market_key.trim().length>0&&typeof r.forecast.model.name==="string"&&r.forecast.model.name.trim().length>0&&r.forecast.model.name.length<=120&&typeof r.forecast.model.version==="string"&&r.forecast.model.version.trim().length>0&&r.forecast.model.version.length<=80&&typeof r.metrics.most_likely_correct==="boolean"&&Number.isFinite(r.metrics.brier_score)&&r.metrics.brier_score>=0&&r.metrics.brier_score<=2&&Number.isFinite(r.metrics.log_loss)&&r.metrics.log_loss>=0;
 const summarize=rows=>({sample_size:rows.length,accuracy:rows.filter(r=>r.metrics.most_likely_correct).length/rows.length,mean_brier_score:rows.reduce((s,r)=>s+r.metrics.brier_score,0)/rows.length,mean_log_loss:rows.reduce((s,r)=>s+r.metrics.log_loss,0)/rows.length});
 function compare(records,options){
  const opts=options||{},minimum=opts.minimum_sample_size===undefined?5:opts.minimum_sample_size;
  if(!Number.isInteger(minimum)||minimum<1||minimum>100000)return{status:"invalid_options",minimum_sample_size:null,models:[],cohort:[],excluded_duplicate_keys:[]};
  if(!Array.isArray(records))return{status:"invalid_records",minimum_sample_size:minimum,models:[],cohort:[],excluded_duplicate_keys:[]};
  const groups=new Map();
  for(const r of records){
   if(!validRecord(r))return{status:"invalid_records",minimum_sample_size:minimum,models:[],cohort:[],excluded_duplicate_keys:[]};
   const model=modelOf(r);if(!groups.has(model))groups.set(model,new Map());
   const map=groups.get(model),key=keyOf(r);
   if(map.has(key))map.set(key,null);else map.set(key,r);
  }
  if(groups.size<2)return{status:"insufficient_models",minimum_sample_size:minimum,models:[],cohort:[],excluded_duplicate_keys:[]};
  const duplicateKeys=[...new Set([...groups.values()].flatMap(m=>[...m].filter(([,v])=>v===null).map(([k])=>k)))].sort();
  const usable=[...groups].map(([name,map])=>({name,map:new Map([...map].filter(([k,v])=>v!==null&&!duplicateKeys.includes(k)))}));
  let common=[...usable[0].map.keys()].filter(k=>usable.every(g=>g.map.has(k))).sort();
  const cohort=common.map(k=>{const [fixture_id,market_key]=JSON.parse(k);return{fixture_id,market_key};});
  const models=usable.map(g=>{const rows=common.map(k=>g.map.get(k));return{name:JSON.parse(g.name)[0]+" · "+JSON.parse(g.name)[1],...(rows.length?summarize(rows):{sample_size:0,accuracy:null,mean_brier_score:null,mean_log_loss:null})};});
  return{status:common.length>=minimum?"comparable":"insufficient_shared_sample",minimum_sample_size:minimum,shared_sample_size:common.length,cohort,models,excluded_duplicate_keys:duplicateKeys,ranking:null};
 }
 return Object.freeze({compare});
});
