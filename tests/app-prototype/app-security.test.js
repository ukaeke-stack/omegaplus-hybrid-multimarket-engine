const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const app=fs.readFileSync(path.resolve(__dirname,"../../app-prototype/app.js"),"utf8");

test("dynamic fixture content is HTML-escaped before insertion into markup",()=>{
 assert.match(app,/function escapeHTML\(value\)/);
 assert.match(app,/function row\(f\)[\s\S]*?escapeHTML\(f\.home\)[\s\S]*?escapeHTML\(f\.away\)/);
 assert.match(app,/escapeHTML\(f\.venue\)/);
 assert.match(app,/escapeHTML\(assessment\.issues\.join/);
 assert.match(app,/function escapeHistoryText\(value\)\{return escapeHTML\(value\);\}/);
});

test("restored session state is type-checked and market assignments are allow-listed",()=>{
 assert.match(app,/Array\.isArray\(saved\)/);
 assert.match(app,/Array\.isArray\(savedOrder\)/);
 assert.match(app,/Object\.fromEntries\(Object\.entries\(savedMarkets\)\.filter/);
 assert.match(app,/const allowedMarkets=new Set\(\[/);
 assert.match(app,/allowedMarkets\.has\(marketAssignments\[f\.id\]\)/);
});

test("forecast interaction remains offline and does not create a network request",()=>{
 assert.match(app,/forecast_provider_not_configured/);
 assert.match(app,/No request was sent/);
 assert.doesNotMatch(app,/fetch\s*\(/);
});
