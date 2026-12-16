const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const root=path.join(__dirname,"../.."),read=p=>fs.readFileSync(path.join(root,p),"utf8");
test("full workspace assets are loaded after the existing prototype controllers",()=>{
 const html=read("app-prototype/index.html");
 assert.match(html,/full-workspace\.css/);
 assert.ok(html.indexOf("intelligence-ui.js")<html.indexOf("full-workspace.js"));
});
test("workspace exposes the complete football research navigation catalogue",()=>{
 const js=read("app-prototype/full-workspace.js");
 for(const key of ["matchday","tips","competitions","teams","players","projections","builders","research","assistant","newsroom","saved","notifications","account"]) assert.ok(js.includes('"'+key+'"'),key);
});
test("workspace screens expose empty states instead of inventing fixtures, profiles, tips or projections",()=>{
 const js=read("app-prototype/full-workspace.js");
 for(const phrase of ["No fixture records available","No published picks available","No verified team profiles","No verified player profiles","No OMEGAPLUS projections available","No newsroom articles available"]) assert.ok(js.includes(phrase),phrase);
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

test("research tools invoke OMEGAPLUS verified analytics rather than external prediction providers",()=>{
 const js=read("app-prototype/full-workspace.js"),html=read("app-prototype/index.html");
 assert.match(html,/research-analytics\.js/);
 assert.match(js,/OmegaResearchAnalytics\.summarizeTeam/);
 assert.match(js,/OmegaResearchAnalytics\.summarizePlayerHitRate/);
 assert.match(js,/OmegaResearchAnalytics\.compareTeams/);
 assert.match(js,/data-analytics-kind/);
 assert.match(js,/only verified completed matches or verified observations were included/);
});

test("referee research screen uses verified event analytics",()=>{
 const js=read("app-prototype/full-workspace.js"),core=read("app-prototype/research-analytics.js");
 assert.match(js,/summarizeRefereeEvents/);
 assert.match(js,/data-analytics-kind/);
 assert.match(core,/penalty_awarded/);
 assert.match(core,/event_not_verified/);
});

test("Match Centre uses canonical fixture adapter and functional Nigeria-time filters",()=>{
 const js=read("app-prototype/full-workspace.js"),html=read("app-prototype/index.html"),contract=read("app-prototype/match-centre-data.js");
 assert.ok(html.includes("match-centre-data.js"));
 assert.match(js,/OmegaMatchCentreFixtureSource/);
 assert.match(js,/renderMatchdayResults/);
 assert.match(js,/data-match-centre-open/);
 assert.match(js,/ow-matchday-search/);
 assert.match(js,/ow-matchday-competition/);
 assert.ok(contract.includes("Africa/Lagos"));
 assert.match(contract,/conflicting_fixture_identity/);
});
