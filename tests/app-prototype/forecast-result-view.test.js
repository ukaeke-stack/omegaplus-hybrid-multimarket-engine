const test=require("node:test");
const assert=require("node:assert/strict");
const {renderForecastResult,renderJobState,renderEmpty}=require("../../app-prototype/forecast-result-view.js");
const {validateForecastResult}=require("../../app-prototype/forecast-result-contract.js");
const {validateResponse}=require("../../app-prototype/research-job-response.js");
const result={
 schema_version:"1.0",result_id:"res-20",request_id:"req-20",generated_at:"2026-12-14T10:05:00Z",
 model:{name:"omegaplus-research",version:"0.2.0",calibration:{status:"unknown"}},
 forecasts:[{fixture_id:"fx-20",markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:0.64},{key:"no",probability:0.36}],confidence:{score:0.71,basis:"model_ensemble"},uncertainty:{level:"medium",explanation:"Limited verified sample.",interval:{lower:0.55,upper:0.72}}}]}],
 provenance:{sources:[{source_id:"stats-feed-a",source_type:"statistics_provider",retrieved_at:"2026-12-14T10:00:00Z"}],data_as_of:"2026-12-14T10:00:00Z"},warnings:["Line-up data unavailable."]
};
const job=(status,payload={})=>({schema_version:"1.0",request_id:"req-20",job_id:"job-20",status,created_at:"2026-12-14T10:00:00Z",updated_at:"2026-12-14T10:05:00Z",...payload});
const options={validateJob:validateResponse,validateResult:validateForecastResult};
test("renders validated results as readable cards with separate probability and confidence",()=>{
 const html=renderJobState(job("completed",{result}),options);
 assert.match(html,/forecast-card/);assert.match(html,/Probability/);assert.match(html,/Confidence score/);
 assert.match(html,/64\.0%/);assert.match(html,/71\.0%/);assert.match(html,/model ensemble/i);
});
test("renders uncertainty, interval, provenance, model and warnings",()=>{
 const html=renderForecastResult(result,validateForecastResult);
 for(const text of ["Limited verified sample","55.0%","72.0%","stats-feed-a","Statistics Provider","Data as of","Line-up data unavailable","omegaplus-research","Calibration: Unknown"])assert.ok(html.includes(text),text);
});
test("escapes untrusted fixture, provenance and warning strings",()=>{
 const bad=structuredClone(result);bad.forecasts[0].fixture_id="<script>alert(1)</script>";bad.provenance.sources[0].source_id="<img src=x>";bad.warnings=["<svg onload=alert(1)>"];
 const html=renderForecastResult(bad,validateForecastResult);
 assert.doesNotMatch(html,/<script>|<img|<svg/);assert.match(html,/&lt;script&gt;/);
});
test("rejects malformed results rather than rendering their values",()=>{
 const bad=structuredClone(result);bad.forecasts[0].markets[0].outcomes[0].probability=1.4;
 const html=renderForecastResult(bad,validateForecastResult);
 assert.match(html,/Forecast result rejected/);assert.doesNotMatch(html,/140\.0%/);
});
test("failed job displays failure state and stable error code, not a fake pick",()=>{
 const html=renderJobState(job("failed",{error:{code:"provider_timeout",retryable:true}}),options);
 assert.match(html,/Forecast failed/);assert.match(html,/provider_timeout/);assert.match(html,/Retry eligible: Yes/);assert.match(html,/data-retryable="true"/);assert.match(html,/new job/);assert.doesNotMatch(html,/Probability/);
 assert.match(html,/Retry requirements/);assert.match(html,/Keep the original request ID: req-20/);assert.match(html,/new job ID/);assert.match(html,/failed job job-20/);assert.match(html,/begin in accepted state/);assert.match(html,/creation timestamp must not precede this failure update/);assert.match(html,/no forecast provider is configured/);
});
test("abstained job explains no selection and reason",()=>{
 const html=renderJobState(job("abstained",{abstention:{reason_code:"insufficient_data",explanation:"Recent inputs are incomplete."}}),options);
 assert.match(html,/Forecast abstained/);assert.match(html,/Insufficient Data/);assert.match(html,/Recent inputs are incomplete/);assert.doesNotMatch(html,/Probability/);
});
test("active job states never imply a result is ready",()=>{
 for(const status of ["accepted","queued","processing"]){const html=renderJobState(job(status),options);assert.match(html,/not complete/i);assert.doesNotMatch(html,/forecast-card/);}
});
test("empty state does not imply a forecast was generated",()=>assert.match(renderEmpty(),/Live submission is disabled/));

test("failed job distinguishes non-retryable outcomes and escapes error text",()=>{
 const html=renderJobState(job("failed",{error:{code:"<script>bad</script>",retryable:false}}),options);
 assert.match(html,/Retry eligible: No/);assert.match(html,/data-retryable="false"/);
 assert.match(html,/not eligible for retry/i);assert.match(html,/&lt;script&gt;/);
 assert.doesNotMatch(html,/<script>/);
});

test("validated job identity, state and update time are visible for every job outcome",()=>{
 for(const status of ["accepted","queued","processing","failed","abstained","completed"]){
  const payload=status==="failed"?{error:{code:"timeout",retryable:true}}:status==="abstained"?{abstention:{reason_code:"insufficient_data"}}:status==="completed"?{result}: {};
  const html=renderJobState(job(status,payload),options);
  assert.match(html,/forecast-job-tracking/);
  assert.match(html,/Request ID/);assert.match(html,/req-20/);
  assert.match(html,/Job ID/);assert.match(html,/job-20/);
  assert.match(html,/Job status/);assert.match(html,new RegExp(status.charAt(0).toUpperCase()+status.slice(1)));
  assert.match(html,/Last updated/);assert.match(html,/14 Dec 2026/);
 }
});
test("job tracking escapes untrusted identifiers",()=>{
 const html=renderJobState(job("queued",{request_id:"<img src=x>",job_id:"<script>bad</script>"}),options);
 assert.match(html,/&lt;img src=x&gt;/);assert.match(html,/&lt;script&gt;bad&lt;\/script&gt;/);
 assert.doesNotMatch(html,/<img|<script>/);
});
