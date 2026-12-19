const test=require("node:test");
const assert=require("node:assert/strict");
const http=require("node:http");
const fs=require("node:fs");
const path=require("node:path");
const {chromium}=require("playwright");
const root=path.resolve(__dirname,"../../app-prototype");
const mime={".html":"text/html; charset=utf-8",".js":"text/javascript; charset=utf-8",".css":"text/css; charset=utf-8",".json":"application/json; charset=utf-8"};
test("application browser workflow: navigation, selection, export, history, recovery and mobile",async()=>{
 const server=http.createServer((req,res)=>{
  const pathname=decodeURIComponent(new URL(req.url,"http://localhost").pathname);
  const file=path.resolve(root,"."+pathname);
  if(!file.startsWith(root+path.sep)){res.writeHead(403);return res.end("Forbidden");}
  fs.readFile(file,(error,body)=>{if(error){res.writeHead(404);return res.end("Not found");}res.writeHead(200,{"content-type":mime[path.extname(file)]||"application/octet-stream"});res.end(body);});
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 let browser;
 try{
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||undefined});
  const context=await browser.newContext({acceptDownloads:true,viewport:{width:1280,height:900}});
  const page=await context.newPage(),pageErrors=[];
  page.on("pageerror",error=>pageErrors.push(error.stack || error.message));
  await page.goto("http://127.0.0.1:"+server.address().port+"/index.html");
  await page.getByRole("heading",{name:"Football matchday"}).waitFor();
  // Exercise the legacy shell's exported canonical navigator directly.
  // Full-workspace action wiring is covered by workspace contract tests.
  await page.waitForFunction(() => typeof window.OmegaLegacyFixtureView?.showFixtures === "function", null, {timeout:5000}).catch(() => { throw new Error("Legacy fixture bridge was not initialized. Browser errors: " + pageErrors.join(" | ")); });
  await page.evaluate(() => window.OmegaLegacyFixtureView.showFixtures());
  await page.locator("#view-fixtures.active #fixture-search").waitFor({state:"visible"});
  await page.locator("#all-fixtures [data-detail='fx-101']").waitFor({state:"visible"});
  await page.locator("#fixture-search").fill("Northbridge");
  await page.waitForFunction(()=>{const node=document.querySelector("#result-count");return Boolean(node&&/1 fixture record\(s\)/.test(node.textContent));});
  assert.match(await page.locator("#result-count").textContent(),/1 fixture record\(s\)/);
  await page.locator("#all-fixtures [data-detail='fx-101']").waitFor({state:"visible"});
  await page.locator("#all-fixtures [data-detail='fx-101']").click();
  const statsTab=page.getByRole("tab",{name:"Statistics"});
  await statsTab.click();
  assert.equal(await statsTab.getAttribute("aria-selected"),"true");
  assert.equal(await statsTab.getAttribute("tabindex"),"0");
  assert.equal(await page.locator("#match-centre-panel").getAttribute("aria-labelledby"),"match-tab-statistics");
  await statsTab.press("End");
  assert.equal(await page.getByRole("tab",{name:"Lineups"}).getAttribute("aria-selected"),"true");
  await page.getByRole("tab",{name:"Lineups"}).press("ArrowLeft");
  assert.equal(await page.getByRole("tab",{name:"Projections"}).getAttribute("aria-selected"),"true");
  await page.getByRole("tab",{name:"Projections"}).press("ArrowRight");
  assert.equal(await page.getByRole("tab",{name:"Lineups"}).getAttribute("aria-selected"),"true");
  await page.getByRole("tab",{name:"Lineups"}).press("ArrowRight");
  const overviewTab=page.getByRole("tab",{name:"Overview"});
  assert.equal(await overviewTab.getAttribute("aria-selected"),"true");
  assert.equal(await page.locator("[role='tab'][tabindex='0']").count(),1);
  assert.equal(await page.locator("[role='tab'][aria-selected='true']").count(),1);
  await overviewTab.press("End");
  assert.equal(await page.getByRole("tab",{name:"Lineups"}).getAttribute("aria-selected"),"true");
  await page.getByRole("tab",{name:"Lineups"}).press("Home");
  assert.equal(await overviewTab.getAttribute("aria-selected"),"true");
  await page.getByRole("tab",{name:"Overview"}).click();
  await page.locator("#fixture-detail").getByRole("button",{name:/Add to research set/}).click();
  await page.locator('[data-workspace-view="builders"]').click();
  await page.getByRole("button",{name:"Open research-set builder"}).click();
  await page.locator('[data-market-fixture="fx-101"]').selectOption("over_2_5");
  assert.equal(await page.locator("#builder-total").textContent(),"1");
  assert.equal(await page.locator("#market-assignment-count").textContent(),"1");
  const downloadPromise=page.waitForEvent("download");
  await page.locator("#export-research-set").click();
  const download=await downloadPromise;
  assert.match(download.suggestedFilename(),/^omegaplus-research-set-.*\.json$/);
  assert.match(await page.locator("#export-status").textContent(),/not submitted/i);
  await page.locator('[data-workspace-view="history"]').click();
  await page.getByRole("button",{name:"Open request history"}).click();
  await page.locator(".history-card").waitFor();
  assert.equal(await page.locator("#request-history-count").textContent(),"1");
  await page.locator("[data-request-inspect]").click();
  await page.locator("#request-history-detail").getByText("over_2_5").waitFor();
  const recovery=page.waitForEvent("download");
  await page.locator("#request-history-detail [data-request-download]").click();
  assert.match((await recovery).suggestedFilename(),/^omegaplus-research-set-.*\.json$/);
  await page.locator("#request-history-list [data-request-cancel]").click();
  await page.locator("#request-history-feedback").getByText("Request cancelled locally.").waitFor();
  await page.reload();
  await page.locator('[data-workspace-view="history"]').click();
  await page.getByRole("button",{name:"Open request history"}).click();
  await page.locator(".history-card").waitFor();
  assert.equal(await page.locator("#request-history-count").textContent(),"1");
  await page.locator("#request-history-search").fill("Northbridge");
  assert.equal(await page.locator("#request-history-count").textContent(),"1");
  await page.locator("#request-history-search").fill("created");
  assert.equal(await page.locator("#request-history-count").textContent(),"1");
  await page.locator("#request-history-search").fill("no matching fixture");
  assert.equal(await page.locator("#request-history-count").textContent(),"0");
  await page.locator("#request-history-list").getByText(/No request records match/).waitFor();
  await page.locator("#request-history-search").fill("");
  await page.locator("#request-history-status").selectOption("cancelled");
  assert.equal(await page.locator("#request-history-count").textContent(),"1");
  await page.locator("#request-history-status").selectOption("");
  await page.locator("[data-request-inspect]").click();
  await page.locator("#request-history-detail").getByText("cancelled",{exact:true}).waitFor();
  await page.locator("#request-history-detail .request-event-timeline").getByText(/created/).waitFor();
  await page.locator("#request-history-detail .request-event-timeline li").first().locator("time").waitFor();
  await page.locator("#command-input").count().then(async n=>{assert.equal(n,1);});
  await page.locator('[data-workspace-view="command"]').click();
  await page.getByRole("button",{name:"Open command interface"}).click();
  await page.locator("#command-input").fill("open request history");
  await page.locator("#run-command").click();
  await page.locator("#page-name").getByText("Request History").waitFor();
  await page.setViewportSize({width:390,height:844});
  await page.locator("#menu-toggle").click();
  assert.equal(await page.locator("#menu-toggle").getAttribute("aria-expanded"),"true");
  await page.locator("#main-navigation [data-workspace-view='matchday']").click();
  assert.equal(await page.locator("#menu-toggle").getAttribute("aria-expanded"),"false");
  // Verify the new workspace itself, not only the legacy mobile navigation.
  const matchdayLayout=await page.locator("#workspace-screen").evaluate(el=>({
   clientWidth:el.clientWidth,scrollWidth:el.scrollWidth,
   dateVisible:!!el.querySelector("#ow-date") && el.querySelector("#ow-date").getBoundingClientRect().width>0,
   datebarWidth:el.querySelector(".ow-datebar")?.getBoundingClientRect().width
  }));
  assert.ok(matchdayLayout.clientWidth>0,"full workspace should be visible on mobile");
  assert.ok(matchdayLayout.scrollWidth<=matchdayLayout.clientWidth+1,"matchday workspace must not create horizontal page overflow");
  assert.equal(matchdayLayout.dateVisible,true,"matchday date control should remain visible on mobile");
  await page.locator("#menu-toggle").click();
  assert.equal(await page.locator("#menu-toggle").getAttribute("aria-expanded"),"true");
  await page.locator("#main-navigation [data-workspace-view='tips']").click();
  const mobileTabs=page.locator("#workspace-screen .ow-tabbar");
  await mobileTabs.waitFor({state:"visible"});
  const tabLayout=await mobileTabs.evaluate(el=>({clientWidth:el.clientWidth,scrollWidth:el.scrollWidth,overflowX:getComputedStyle(el).overflowX}));
  assert.ok(tabLayout.clientWidth>0,"workspace tabs should be visible on mobile");
  assert.ok(["auto","scroll"].includes(tabLayout.overflowX),"workspace tabs should support horizontal scrolling");
  assert.ok(tabLayout.scrollWidth>=tabLayout.clientWidth,"tab content should fit or be horizontally scrollable");
  await page.locator("#main-navigation [data-workspace-view='matchday']").click();
  assert.deepEqual(pageErrors,[]);
  assert.equal(await page.evaluate(()=>window.escapeHTML('<img src=x onerror=alert(1)>')), '&lt;img src=x onerror=alert(1)&gt;');
  const corrupted=await context.newPage(),corruptErrors=[];
  corrupted.on("pageerror",error=>corruptErrors.push(error.message));
  await corrupted.addInitScript(()=>{
   sessionStorage.setItem("omegaplus.research-set.v1",JSON.stringify({unexpected:true}));
   sessionStorage.setItem("omegaplus.market-assignments.v1",JSON.stringify(["unexpected"]));
   sessionStorage.setItem("omegaplus.fixture-order.v1",JSON.stringify({unexpected:true}));
  });
  await corrupted.goto("http://127.0.0.1:"+server.address().port+"/index.html");
  await corrupted.locator('[data-workspace-view="builders"]').click();
  await corrupted.getByRole("button",{name:"Open research-set builder"}).click();
  assert.equal(await corrupted.locator("#builder-total").textContent(),"0");
  assert.deepEqual(corruptErrors,[]);
  await context.close();
 }finally{
  if(browser)await browser.close();
  await new Promise(resolve=>server.close(resolve));
 }
});
