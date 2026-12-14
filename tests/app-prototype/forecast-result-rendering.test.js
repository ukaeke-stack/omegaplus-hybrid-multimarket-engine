const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
global.ResearchJobResponse=require("../../app-prototype/research-job-response.js");
global.ForecastResultContract=require("../../app-prototype/forecast-result-contract.js");
const view=require("../../app-prototype/forecast-result-view.js");
const result={
 schema_version:"1.0",result_id:"result-7",request_id:"request-7",generated_at:"2026-12-14T10:05:00Z",
 model:{name:"OMEGAPLUS",version:"0.2.0",calibration:{status:"unknown"}},
 forecasts:[{fixture_id:"fixture-7",markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:0.63},{key:"no",probability:0.37}],confidence:{score:0.48,basis:"heuristic"},uncertainty:{level:"medium",explanation:"Recent verified sample is limited.",interval:{lower:0.54,upper:0.71}}}]}],
 provenance:{sources:[{source_id:"stats-source",source_type:"statistics_provider",retrieved_at:"2026-12-14T10:00:00Z"}],data_as_of:"2026-12-14T10:00:00Z"},warnings:["Line-up data not confirmed."]
};
function job(status,payload={}){return {schema_version:"1.0",request_id:"request-7",job_id:"job-7",status,created_at:"2026-12-14T10:04:00Z",updated_at:"2026-12-14T10:05:00Z",...payload};}
test("completed result renders probability and confidence as separate labelled values",()=>{
 const output=view.renderObservation(job("completed",{result}));
 assert.equal(output.ok,true);assert.equal(output.kind,"completed");
 assert.match(output.html,/Outcome probability distribution/);
 assert.match(output.html,/63\.0%/);
 assert.match(output.html,/Confidence indicator/);
 assert.match(output.html,/48\.0%/);
 assert.match(output.html,/heuristic/);
 assert.match(output.html,/Separate from outcome probability/);
});
test("completed cards show uncertainty, source provenance, model and warnings",()=>{
 const html=view.renderObservation(job("completed",{result})).html;
 for(const value of ["Uncertainty: medium","Recent verified sample is limited.","54.0% – 71.0%","Source provenance","stats-source","statistics provider","Data as of:","OMEGAPLUS","Line-up data not confirmed."])assert.ok(html.includes(value),value);
});
test("missing confidence is not inferred from outcome probability",()=>{
 const data=structuredClone(result);delete data.forecasts[0].markets[0].confidence;
 const html=view.renderObservation(job("completed",{result:data})).html;
 assert.match(html,/Confidence indicator/);assert.match(html,/Not supplied/);
});
test("failed job renders safe failure details without fabricated predictions",()=>{
 const output=view.renderObservation(job("failed",{error:{code:"provider_timeout",retryable:true}}));
 assert.equal(output.kind,"failed");assert.match(output.html,/Forecast failed/);assert.match(output.html,/provider_timeout/);assert.match(output.html,/Retryable/);assert.doesNotMatch(output.html,/Outcome probability distribution|Confidence indicator/);
});
test("abstained job renders reason and explanation without predictions",()=>{
 const output=view.renderObservation(job("abstained",{abstention:{reason_code:"insufficient_data",explanation:"Coverage below minimum threshold."}}));
 assert.equal(output.kind,"abstained");assert.match(output.html,/No prediction issued/);assert.match(output.html,/insufficient_data/);assert.match(output.html,/Coverage below minimum threshold/);assert.doesNotMatch(output.html,/Outcome probability distribution|Confidence indicator/);
});
test("active job states do not render result cards prematurely",()=>{
 for(const status of ["accepted","queued","processing"]){const output=view.renderObservation(job(status));assert.equal(output.kind,status);assert.match(output.html,/No prediction values are available yet/);}
});
test("invalid job and invalid result fail closed",()=>{
 assert.equal(view.renderObservation({status:"completed"}).kind,"invalid");
 const invalid=structuredClone(result);invalid.forecasts[0].markets[0].outcomes[0].probability=1.5;
 const output=view.renderObservation(job("completed",{result:invalid}));
 assert.equal(output.ok,false);assert.equal(output.code,"invalid_forecast_result");assert.doesNotMatch(output.html,/63\.0%/);
});
test("untrusted text is escaped before rendering",()=>{
 const malicious=structuredClone(result);malicious.warnings=["<img src=x onerror=alert(1)>"];
 const html=view.renderObservation(job("completed",{result:malicious})).html;
 assert.ok(html.includes("&lt;img src=x onerror=alert(1)&gt;"));assert.ok(!html.includes("<img src=x"));
 const failed=view.renderObservation(job("failed",{error:{code:"<script>alert(1)</script>"}})).html;
 assert.ok(failed.includes("&lt;script&gt;"));assert.ok(!failed.includes("<script>"));
});
test("mount writes only validated, escaped output to the provided render target",()=>{
 const target={innerHTML:"",dataset:{}};
 const mounted=view.mount(target,job("completed",{result}));
 assert.deepEqual(mounted,{ok:true,kind:"completed",code:null});
 assert.equal(target.dataset.forecastState,"completed");assert.match(target.innerHTML,/Forecast results/);
});
test("renderer does not initiate network requests or timers",()=>{
 const source=fs.readFileSync(path.join(__dirname,"../../app-prototype/forecast-result-view.js"),"utf8");
 assert.doesNotMatch(source,/\bfetch\s*\(|XMLHttpRequest|\b(setTimeout|setInterval)\s*\(/);
});
