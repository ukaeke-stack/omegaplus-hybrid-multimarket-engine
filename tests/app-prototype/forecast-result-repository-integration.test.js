const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const root=path.join(__dirname,"../..");
test("browser loads job and result validators before the result repository",()=>{
 const html=fs.readFileSync(path.join(root,"app-prototype/index.html"),"utf8");
 const names=["research-job-response.js","forecast-result-contract.js","forecast-result-view.js","forecast-result-repository.js","app.js"];
 const positions=names.map(name=>html.indexOf(name));
 assert.ok(positions.every(p=>p>=0));assert.deepEqual(positions,[...positions].sort((a,b)=>a-b));
});
test("repository is available as a pure module and is not connected to submission",()=>{
 const source=fs.readFileSync(path.join(root,"app-prototype/forecast-result-repository.js"),"utf8");
 const app=fs.readFileSync(path.join(root,"app-prototype/app.js"),"utf8");
 assert.match(source,/root\.OmegaForecastResultRepository=api/);
 assert.doesNotMatch(source,/\b(fetch|XMLHttpRequest|setTimeout|setInterval)\s*\(/);
 assert.doesNotMatch(app,/insertCompleted\s*\(/);
 assert.match(app,/renderForecastJobResponse/);
});
