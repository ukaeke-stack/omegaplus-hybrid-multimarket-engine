const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const root=path.join(__dirname,"../..");
const read=relative=>fs.readFileSync(path.join(root,relative),"utf8");
test("Prediction Centre loads job/result contracts and renderer before app integration",()=>{
 const html=read("app-prototype/index.html");
 const order=["research-job-response.js","forecast-result-contract.js","forecast-result-view.js","app.js"].map(name=>html.indexOf(name));
 assert.ok(order.every(index=>index>=0));assert.deepEqual(order,[...order].sort((a,b)=>a-b));
 assert.match(html,/id="forecast-result-content"/);
});
test("application exposes a presentation-only bridge and mounts the empty state",()=>{
 const app=read("app-prototype/app.js");
 assert.match(app,/OmegaPlusForecastPresentation=Object\.freeze\(\{render:renderForecastJobResponse\}\)/);
 assert.match(app,/renderer\.renderJobState\(response/);
 assert.match(app,/renderForecastJobResponse\(null\)/);
 assert.doesNotMatch(app,/forecast-result-content[\s\S]{0,500}fetch\s*\(/);
});
test("rendering bridge is not wired to the request readiness or submit action",()=>{
 const app=read("app-prototype/app.js");
 const bridge=app.slice(app.indexOf("function renderForecastJobResponse"),app.indexOf("const marketOptions"));
 assert.doesNotMatch(bridge,/fetch\s*\(|XMLHttpRequest|submit/i);
 assert.match(app,/Forecast requests are blocked|No request was sent/);
});
test("presentation stylesheet includes responsive cards and explicit error/abstention states",()=>{
 const css=read("app-prototype/styles.css");
 for(const token of [".forecast-card",".forecast-metrics",".forecast-uncertainty",".forecast-provenance",".forecast-state-error",".forecast-state-abstained","@media(max-width:520px)"])assert.ok(css.includes(token),token);
});
