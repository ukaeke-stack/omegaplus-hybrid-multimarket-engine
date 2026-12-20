const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const root=path.join(__dirname,"../.."),read=p=>fs.readFileSync(path.join(root,p),"utf8");
test("full workspace assets are loaded after the existing prototype controllers",()=>{
 const html=read("app-prototype/index.html");
 assert.match(html,/full-workspace\.css/);
 assert.ok(html.indexOf("intelligence-ui.js")<html.indexOf("full-workspace.js"));
});
test("workspace exposes the complete football research navigation catalogue",()=>{
 const js=read("app-prototype/full-workspace.js");
 for(const key of ["matchday","tips","competitions","teams","players","projections","builders","research","history","command","assistant","newsroom","saved","notifications","account"]) assert.ok(js.includes('"'+key+'"'),key);
});
test("workspace screens expose empty states instead of inventing fixtures, profiles, tips or projections",()=>{
 const js=read("app-prototype/full-workspace.js");
 for(const phrase of ["No verified fixtures to display","No published picks available","No verified team profiles","No verified player profiles","No OMEGAPLUS projections available","No newsroom articles available"]) assert.ok(js.includes(phrase),phrase);
 assert.match(js,/Third-party predictions and model outputs are explicitly excluded/);
});
test("workspace does not make network calls or claim unavailable account services are connected",()=>{
 const js=read("app-prototype/full-workspace.js");
 assert.doesNotMatch(js,/fetch\s*\(|XMLHttpRequest|WebSocket|EventSource/);
 assert.match(js,/authentication, billing, subscription, account profile API/);
});
test("assistant and notification preferences are session-scoped and disclose missing services",()=>{
 const js=read("app-prototype/full-workspace.js");
 assert.match(js,/omegaplus\.assistant\.history\.v1/);
 assert.match(js,/omegaplus\.alert-prefs\.v1/);
 assert.match(js,/Assistant service is not connected yet/);
 assert.match(js,/No alert will be delivered/);
});
test("builder workflows distinguish match, team, same-game and accumulator research",()=>{
 const js=read("app-prototype/full-workspace.js");
 for(const label of ["Match Builder","Team Builder","Same-Game Builder","Acca Builder"]) assert.ok(js.includes(label),label);
 assert.match(js,/correlation-aware calculations/);
});
test("workspace stylesheet includes responsive tablet and mobile layouts",()=>{
 const css=read("app-prototype/full-workspace.css");
 assert.match(css,/@media\(max-width:900px\)/);
 assert.match(css,/@media\(max-width:650px\)/);
 assert.match(css,/@media\(max-width:380px\)/);
});

test("request history and command centre are reachable through workspace handoffs",()=>{
 const js=read("app-prototype/full-workspace.js");
 for(const action of ["legacy-history","legacy-command","Open request history","Open command interface"]) assert.ok(js.includes(action),action);
});


test("Tips and Results reads browser-local prediction ledger records without claiming server confirmation",()=>{const js=read("app-prototype/full-workspace.js");const html=read("app-prototype/index.html");assert.match(js,/readLocalPredictionEvents/);assert.match(js,/omegaplus\.prediction-ledger\.v1/);assert.match(js,/LOCAL BROWSER RECORDS ONLY/);assert.match(js,/not server-confirmed, synchronized, tamper-resistant or production performance data/);assert.match(js,/predictionRecordsPanel\(key\)/);assert.ok(html.indexOf("prediction-record-ledger.js")<html.indexOf("full-workspace.js"));});
test("Tips and Results labels local accuracy as non-authoritative and withholds ROI without odds and stakes",()=>{const js=read("app-prototype/full-workspace.js");assert.match(js,/Local-only · void excluded/);assert.match(js,/voids:outcomes\.filter/);assert.match(js,/const decided=wins\+losses/);assert.match(js,/Requires verified odds and stake records/);assert.match(js,/ROI is unavailable/);assert.match(js,/settled: \{title:/);});

test("Tips & Results reads the local prediction ledger and exposes both publication and settlement evidence",()=>{const js=read("app-prototype/full-workspace.js");assert.match(js,/omegaplus\.prediction-ledger\.v1/);assert.match(js,/LOCAL BROWSER RECORDS ONLY/);assert.match(js,/Publication evidence:/);assert.match(js,/Settlement evidence:/);assert.match(js,/Correction: supersedes/);assert.match(js,/Model:/);});

test("Admin Control Centre is reachable and covers core operational administration domains",()=>{
 const js=read("app-prototype/full-workspace.js"),css=read("app-prototype/full-workspace.css"),client=read("app-prototype/admin-api-client.js");
 assert.match(js,/\["admin","Admin Control Centre"/);
 assert.match(js,/admin:renderAdmin/);
 for(const label of ["Identity & access","Users & moderation","Plans, billing & entitlements","Data providers & API credentials","Collection & scheduling","Models & release governance","Markets & prediction policy","Performance & settlement","Security & audit","Operations & recovery","Application configuration"]) assert.ok(js.includes(label),label);
 assert.match(js,/no administrative writes are active/);
 assert.match(client,/account scope is not configured\. No request was sent/);
 assert.match(js,/Autonomous wagering/);
 assert.match(css,/\.ow-admin-grid/);
});
test("Admin Control Centre does not expose pretend live controls or client-side privilege escalation",()=>{
 const js=read("app-prototype/full-workspace.js");
 const start=js.indexOf("function renderAdmin()");
 const end=js.indexOf("function renderHistory()",start);
 const admin=js.slice(start,end);
 assert.doesNotMatch(admin,/<input|<select|<form/);
 assert.match(admin,/data-workspace-action="admin-api-refresh"/);
 assert.match(admin,/server-side permissions/);
 assert.match(admin,/[Aa]ppend-only audit events/);
});

test("Admin API client performs read-only same-origin session checks without browser-supplied identity",()=>{
 const js=read("app-prototype/admin-api-client.js"),html=read("app-prototype/index.html"),workspace=read("app-prototype/full-workspace.js");
 assert.ok(html.indexOf("admin-api-client.js")<html.indexOf("full-workspace.js"));
 assert.match(js,/credentials:"same-origin"/);
 assert.match(js,/method:"GET"/);
 assert.match(js,/cache:"no-store"/);
 assert.match(js,/\/session/);
 assert.match(js,/\/roles\/assignments/);
 assert.match(js,/\/audit\/events/);
 assert.doesNotMatch(js,/localStorage|sessionStorage|Authorization\s*:/);
 assert.match(workspace,/admin-api-refresh/);
 assert.match(workspace,/window\.OmegaAdminApiClient\.snapshot/);
});

test("Admin API client requires configured account scope and sends it as a server-validated header",()=>{
 const js=read("app-prototype/admin-api-client.js"),html=read("app-prototype/index.html");
 assert.match(js,/omegaplus-admin-account-id/);
 assert.match(js,/X-Account-ID/);
 assert.match(js,/!base\(\) \|\| !accountId\(\)/);
 assert.match(html,/name="omegaplus-admin-api-base" content=""/);
 assert.match(html,/name="omegaplus-admin-account-id" content=""/);
});

test("Admin API session client rejects cross-origin and credential-bearing API base URLs",()=>{
 const js=read("app-prototype/admin-api-client.js");
 assert.match(js,/new URL\(value, window\.location\.origin\)/);
 assert.match(js,/parsed\.origin !== window\.location\.origin/);
 assert.match(js,/parsed\.username \|\| parsed\.password \|\| parsed\.search \|\| parsed\.hash/);
 assert.match(js,/credentials:"same-origin"/);
});

test("Admin Control Centre renders server-returned role, assignment and audit records as escaped read-only data",()=>{
 const js=read("app-prototype/full-workspace.js"),css=read("app-prototype/full-workspace.css");
 for(const phrase of ["Authenticated read-only records","api.roles.roles","api.assignments.assignments","api.audit.events","safe(String(item.subject_id","safe(String(item.action"]) assert.ok(js.includes(phrase),phrase);
 assert.match(js,/readOnlyPanel/);
 assert.match(css,/\.ow-admin-read-grid/);
 assert.match(js,/no administrative writes are active/);
});

test("Admin identity summary uses only the server-confirmed session principal and scope",()=>{
 const js=read("app-prototype/full-workspace.js");
 assert.match(js,/api\.session && api\.session\.subject_id/);
 assert.match(js,/api\.session\.account_id/);
 assert.match(js,/api\.session\.step_up_verified/);
});
