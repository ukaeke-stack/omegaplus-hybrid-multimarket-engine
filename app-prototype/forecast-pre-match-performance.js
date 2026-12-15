/* APP-26: pre-match-only historical reporting composed from APP-22/23/25 contracts. */
(function(root,factory){
 const api=factory(root);
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaPreMatchPerformance=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(root){
 "use strict";
 const isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 function buildPreMatchReport(records,options){
  if(!Array.isArray(records))return {ok:false,code:"records_array_required"};
  const temporal=root&&root.OmegaForecastTemporalIntegrity;
  const reporting=root&&root.OmegaForecastPerformanceReport;
  if(!temporal)return {ok:false,code:"temporal_integrity_contract_unavailable"};
  if(!reporting)return {ok:false,code:"performance_reporting_contract_unavailable"};
  const eligible=[],auditRows=[];
  let afterKickoff=0,unknown=0,invalid=0;
  records.forEach((item,index)=>{
   const audit=temporal.audit([item]);
   if(!audit.ok){invalid++;auditRows.push({index,status:"invalid",reason:audit.code});return;}
   const row=audit.records[0];
   auditRows.push({index,...row});
   if(row.pre_match_performance_eligible){eligible.push(item);return;}
   if(row.status==="forecast_after_kickoff")afterKickoff++;
   else if(row.status==="unknown")unknown++;
   else invalid++;
  });
  const report=reporting.buildReport(eligible,options);
  if(!report.ok)return report;
  return {ok:true,report_version:"1.0",scope:"verified_pre_match_subset_only",input_record_count:records.length,pre_match_eligible_count:eligible.length,forecast_after_kickoff_count:afterKickoff,unknown_timing_count:unknown,invalid_or_unreconciled_count:invalid,performance:report,records:auditRows,guardrails:{timing_source_authentication:"not_independently_verified",provider_authenticity_established:false,pre_match_claims_apply_only_to_included_subset:true,calibration_status:"not_evaluated",causal_or_model_superiority_claims_allowed:false,notes:["Only records passing APP-25 temporal audit and APP-22 settlement reconciliation enter these APP-23 descriptive metrics.","Missing, malformed, unverified or mismatched timing evidence is excluded; it is never inferred.","Fixture-provider source identifiers and verified flags are supplied evidence, not independently authenticated.","Metrics remain descriptive and do not establish calibration, causality, future performance or model superiority."]}};
 }
 return Object.freeze({buildPreMatchReport});
});
