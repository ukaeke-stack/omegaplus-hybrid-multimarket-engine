/* APP-25: pre-match temporal integrity audit for reconciled forecast records. */
(function(root,factory){
 const api=factory(root);
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(root)root.OmegaForecastTemporalIntegrity=api;
})(typeof globalThis!=="undefined"?globalThis:this,function(root){
 "use strict";
 const isRecord=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
 const zonedIso=v=>typeof v==="string"&&/^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?(?:Z|[+-]\\d{2}:\\d{2})$/.test(v)&&Number.isFinite(Date.parse(v));
 function audit(records){
  if(!Array.isArray(records))return {ok:false,code:"records_array_required"};
  const evaluation=root&&root.OmegaForecastEvaluation;
  if(!evaluation)return {ok:false,code:"evaluation_contract_unavailable"};
  let verified=0,afterKickoff=0,unknown=0,invalid=0;
  const rows=records.map((item,index)=>{
   const fail=(status,reason)=>{if(status==="unknown")unknown++;else if(status==="invalid")invalid++;else if(status==="forecast_after_kickoff")afterKickoff++;return {index,status,reason,pre_match_performance_eligible:false};};
   if(!isRecord(item)||!isRecord(item.snapshot)||!isRecord(item.snapshot.result)||!isRecord(item.settlement)||!isRecord(item.fixture_timing))return fail("unknown","required_snapshot_settlement_or_timing_evidence_missing");
   const {snapshot,settlement,fixture_timing:timing}=item;
   const result=snapshot.result;
   const reconciled=evaluation.reconcile(snapshot,settlement);
   if(!reconciled.ok||!reconciled.eligible)return fail("invalid","settlement_not_reconciled_as_verified");
   if(timing.fixture_id!==settlement.fixture_id)return fail("invalid","fixture_timing_identity_mismatch");
   if(timing.verified!==true||!Array.isArray(timing.sources)||timing.sources.length===0||timing.sources.some(s=>!isRecord(s)||typeof s.source_id!=="string"||!s.source_id.trim()||s.source_type!=="fixture_provider"))return fail("unknown","verified_fixture_timing_source_required");
   if(!zonedIso(result.generated_at)||!zonedIso(timing.kickoff_at)||!zonedIso(settlement.settled_at))return fail("unknown","valid_timezone_qualified_timestamps_required");
   const forecastMs=Date.parse(result.generated_at),kickoffMs=Date.parse(timing.kickoff_at),settledMs=Date.parse(settlement.settled_at);
   if(forecastMs>=kickoffMs)return fail("forecast_after_kickoff","forecast_not_generated_before_kickoff");
   if(settledMs<kickoffMs)return fail("invalid","settlement_timestamp_precedes_kickoff");
   verified++;
   return {index,status:"pre_match_timing_verified",reason:null,pre_match_performance_eligible:true,timing:{forecast_generated_at:result.generated_at,kickoff_at:timing.kickoff_at,settled_at:settlement.settled_at,forecast_lead_time_ms:kickoffMs-forecastMs}};
  });
  return {ok:true,audit_version:"1.0",record_count:records.length,pre_match_verified_count:verified,forecast_after_kickoff_count:afterKickoff,unknown_count:unknown,invalid_count:invalid,pre_match_performance_eligible_count:verified,records:rows,guardrails:{fixture_timing_source_authentication:"not_independently_verified",provider_authenticity_established:false,missing_or_ambiguous_timing_is_eligible:false,notes:["Pre-match eligibility requires a reconciled verified settlement and explicit verified fixture kickoff evidence.","Forecast generation must precede kickoff; settlement must not precede kickoff.","A verified flag and source identifier are supplied evidence, not independent source authentication.","This audit does not establish model quality, calibration, causality or future performance."]}};
 }
 return Object.freeze({audit});
});
