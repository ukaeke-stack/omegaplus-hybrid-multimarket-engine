const test=require("node:test");
const assert=require("node:assert/strict");
const http=require("node:http");
const fs=require("node:fs");
const path=require("node:path");
const {chromium}=require("playwright");
const root=path.resolve(__dirname,"../../app-prototype");
const mime={".html":"text/html; charset=utf-8",".js":"text/javascript; charset=utf-8",".css":"text/css; charset=utf-8",".json":"application/json; charset=utf-8"};
test("APP-20 browser integration mounts only validated forecast cards into Prediction Centre",async()=>{
 const server=http.createServer((req,res)=>{
  const pathname=decodeURIComponent(new URL(req.url,"http://localhost").pathname),file=path.resolve(root,"."+pathname);
  if(!file.startsWith(root+path.sep)){res.writeHead(403);return res.end("Forbidden");}
  fs.readFile(file,(error,body)=>{if(error){res.writeHead(404);return res.end("Not found");}res.writeHead(200,{"content-type":mime[path.extname(file)]||"application/octet-stream"});res.end(body);});
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 let browser;
 try{
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||undefined});
  const page=await browser.newPage(),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.goto("http://127.0.0.1:"+server.address().port+"/index.html");
  await page.locator('[data-view="predictions"]').click();
  const result={
   schema_version:"1.0",result_id:"browser-result",request_id:"browser-request",generated_at:"2026-12-14T10:05:00Z",
   model:{name:"OMEGAPLUS",version:"0.2.0",calibration:{status:"unknown"}},
   forecasts:[{fixture_id:"fx-101",markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:0.62},{key:"no",probability:0.38}],confidence:{score:0.44,basis:"heuristic"},uncertainty:{level:"medium",explanation:"Limited sample size."}}]}],
   provenance:{sources:[{source_id:"browser-fixture-source",source_type:"fixture_provider"}],data_as_of:"2026-12-14T10:00:00Z"},warnings:[]
  };
  const observation={schema_version:"1.0",request_id:"browser-request",job_id:"browser-job",status:"completed",created_at:"2026-12-14T10:04:00Z",updated_at:"2026-12-14T10:05:00Z",result};
  const mounted=await page.evaluate(job=>window.renderOmegaForecastObservation(job),observation);
  assert.deepEqual(mounted,{ok:true,kind:"completed",code:null});
  await page.locator("#forecast-response .forecast-fixture-card").waitFor();
  assert.match(await page.locator("#forecast-response").innerText(),/Outcome probability distribution/);
  assert.match(await page.locator("#forecast-response").innerText(),/Confidence indicator/);
  assert.match(await page.locator("#forecast-response").innerText(),/Source provenance/);
  const malicious=structuredClone(observation);
  malicious.result.warnings=["<img src=x onerror=alert(1)>"];
  await page.evaluate(job=>window.renderOmegaForecastObservation(job),malicious);
  assert.equal(await page.locator("#forecast-response img").count(),0);
  assert.match(await page.locator("#forecast-response").innerText(),/<img src=x onerror=alert\(1\)>/);
  const invalid=structuredClone(observation);invalid.result.forecasts[0].markets[0].outcomes[0].probability=1.5;
  const rejected=await page.evaluate(job=>window.renderOmegaForecastObservation(job),invalid);
  assert.deepEqual(rejected,{ok:false,kind:"invalid",code:"invalid_forecast_result"});
  assert.match(await page.locator("#forecast-response").innerText(),/failed forecast-result validation/);
  assert.deepEqual(errors,[]);
 }finally{
  if(browser)await browser.close();
  await new Promise(resolve=>server.close(resolve));
 }
});
