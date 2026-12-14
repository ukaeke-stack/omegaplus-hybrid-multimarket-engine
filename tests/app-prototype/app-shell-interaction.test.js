const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const root=path.resolve(__dirname,"../..");
const html=fs.readFileSync(path.join(root,"app-prototype/index.html"),"utf8");
const app=fs.readFileSync(path.join(root,"app-prototype/app.js"),"utf8");
const css=fs.readFileSync(path.join(root,"app-prototype/styles.css"),"utf8");
function ids(source){return new Set([...source.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]));}
test("every navigation item resolves to an existing application view",()=>{
 const nav=[...html.matchAll(/data-view="([^"]+)"/g)].map(m=>m[1]);
 const views=[...html.matchAll(/id="view-([^"]+)"/g)].map(m=>m[1]);
 assert.deepEqual([...new Set(nav)].sort(),[...new Set(views)].sort());
 assert.match(app,/function go\(view\)/);
});
test("fixture discovery exposes searchable filters, selection and detail controls",()=>{
 for(const id of ["fixture-search","date-filter","competition-filter","country-filter","status-filter","all-fixtures","fixture-detail","select-visible","clear-visible"])assert.ok(ids(html).has(id),id);
 for(const selector of ["[data-select]","[data-detail]"])assert.ok(app.includes(selector));
 assert.match(app,/function filteredFixtures\(\)/);
});
test("research builder exposes ordering, market assignment, validation and export controls",()=>{
 for(const id of ["builder-sort","selected-fixtures","validate-research-set","clear-selections","export-research-set","export-status"])assert.ok(ids(html).has(id),id);
 assert.match(app,/data-market-fixture/);
 assert.match(app,/function validateResearchSet\(\)/);
 assert.match(app,/function exportResearchSet\(\)/);
});
test("command centre routes navigation, fixture search and market selection",()=>{
 for(const id of ["command-input","run-command","command-feedback"])assert.ok(ids(html).has(id),id);
 assert.match(app,/function runCommand\(raw\)/);
 assert.match(app,/open request history/);
 assert.match(html,/data-command="open request history"/);
});
test("request history supports inspection, recovery, cancellation and status announcements",()=>{
 for(const id of ["request-history-list","request-history-count","request-history-detail","request-history-feedback","refresh-request-history"])assert.ok(ids(html).has(id),id);
 for(const hook of ["data-request-inspect","data-request-download","data-request-cancel"])assert.ok(app.includes(hook),hook);
 assert.match(html,/aria-live="polite"/);
 assert.match(app,/prepared_not_submitted|submitted!==false/);
});
test("mobile navigation has an explicit accessible control relationship",()=>{
 assert.match(html,/id="menu-toggle"[^>]*aria-controls="main-navigation"[^>]*aria-expanded="false"/);
 assert.match(html,/id="main-navigation"[^>]*aria-label="Main navigation"/);
 assert.match(app,/setAttribute\("aria-expanded",String\(/);
 assert.match(css,/@media\s*\(max-width:/);
});
test("forecast workflow stays offline and no live submit action is wired into the shell",()=>{
 assert.match(html,/No live feeds, probabilities or predictions are connected/);
 assert.match(app,/forecast_provider_not_configured/);
 assert.match(app,/No request was sent/);
 assert.doesNotMatch(html,/<button[^>]*type="submit"/i);
 assert.doesNotMatch(app,/fetch\s*\(/);
});
test("browser session storage failure has a usable in-memory request fallback",()=>{
 assert.match(app,/fallbackIds=new Set\(\)/);
 assert.match(app,/fallback\.save\(record\)/);
 assert.match(app,/fallback\.list\(\)/);
});
