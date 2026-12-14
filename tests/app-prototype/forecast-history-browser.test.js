const test=require("node:test");
const assert=require("node:assert/strict");
const http=require("node:http");
const fs=require("node:fs");
const path=require("node:path");
const {chromium}=require("playwright");
const root=path.resolve(__dirname,"../../app-prototype");
const mime={".html":"text/html; charset=utf-8",".js":"text/javascript; charset=utf-8",".css":"text/css; charset=utf-8"};
test("APP-21 browser workflow records validated snapshots and compares forecast history",async()=>{
 const server=http.createServer((req,res)=>{
  const pathname=decodeURIComponent(new URL(req.url,"http://localhost").pathname),file=path.resolve(root,"."+pathname);
  if(!file.startsWith(root+path.sep)){res.writeHead(403);return res.end("Forbidden");}
  fs.readFile(file,(error,body)=>{if(error){res.writeHead(404);return res.end("Not found");}res.writeHead(200,{"content-type":mime[path.extname(file)]||"application/octet-stream"});res.end(body);});
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 let browser;
 try{
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||undefined});
  const context=await browser.newContext(),page=await context.newPage(),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.goto("http://127.0.0.1:"+server.address().port+"/index.html");
  const makeJob=(jobId,updated,version,yes,confidence)=>({
   schema_version:"1.0",request_id:"request-history-1",job_id:jobId,status:"completed",created_at:"2026-12-14T09:00:00Z",updated_at:updated,
   result:{schema_version:"1.0",result_id:"result-"+jobId,request_id:"request-history-1",generated_at:updated,model:{name:"OMEGAPLUS",version,calibration:{status:"unknown"}},
    forecasts:[{fixture_id:"fixture-1",markets:[{market_key:"over_2_5",selected_outcome_key:"yes",outcomes:[{key:"yes",probability:yes},{key:"no",probability:1-yes}],confidence:{score:confidence,basis:"heuristic"},uncertainty:{level:"medium",explanation:"Illustrative test uncertainty."}}]}],
    provenance:{sources:[{source_id:"test-source",source_type:"statistics_provider"}],data_as_of:updated},warnings:[]}
  });
  const first=makeJob("job-1","2026-12-14T09:10:00Z","1.0",.6,.5);
  const second=makeJob("job-2","2026-12-14T10:10:00Z","2.0",.7,.65);
  assert.equal((await page.evaluate(job=>window.recordOmegaForecastObservation(job),first)).ok,true);
  assert.equal((await page.evaluate(job=>window.recordOmegaForecastObservation(job),second)).ok,true);
  await page.locator('[data-view="forecast-history"]').click();
  assert.equal(await page.locator("#forecast-history-count").textContent(),"2");
  assert.equal(await page.locator("#forecast-history-list .history-card").count(),2);
  await page.locator("[data-forecast-compare]").first().click();
  await page.locator("#forecast-comparison").getByText("1.0", {exact:false}).first().waitFor();
  assert.match(await page.locator("#forecast-comparison").innerText(),/2.0/);
  assert.match(await page.locator("#forecast-comparison").innerText(),/\+10.0 percentage points/);
  assert.match(await page.locator("#forecast-comparison").innerText(),/\+15.0 points/);
  assert.deepEqual(errors,[]);
  await context.close();
 }finally{
  if(browser)await browser.close();
  await new Promise(resolve=>server.close(resolve));
 }
});
