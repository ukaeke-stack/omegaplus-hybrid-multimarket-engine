const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "../..");
const read = (name) => fs.readFileSync(path.join(root, name), "utf8");

test("prototype loads only its implemented application entry point", () => {
  const html = read("app-prototype/index.html");
  assert.match(html, /<script src="\.\/app\.js" defer><\/script>/);
  for (const missingModule of [
    "fixture-contract.js", "research-request-contract.js",
    "forecast-evaluation.js", "forecast-evaluation-view.js",
  ]) assert.doesNotMatch(html, new RegExp(missingModule.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
});

test("mobile shell implements navigation, command routing and explicit offline guards", () => {
  const app = read("app-prototype/app.js");
  for (const token of [
    "function showView", "function runCommand", "menu-toggle",
    "check-forecast-readiness", "Request blocked", "No verified fixtures",
    "forecast-market",
  ]) assert.ok(app.includes(token), token);
});

test("prototype keeps forecast submission blocked and reads only the authenticated ledger API", () => {
  const html = read("app-prototype/index.html");
  const app = read("app-prototype/app.js");
  assert.match(html, /No verified fixture feed is configured/);
  assert.match(app, /forecast submission remains disabled/i);
  assert.match(app, /No fixtures loaded/);
  assert.match(app, /fetch\("\/api\/v1\/reports\?limit=50"/);\n  assert.match(app, /fetch\(`\/api\/v1\/reports\//);\n  assert.match(app, /fetch\(`\/api\/v1\/performance\?date=/);\n  assert.doesNotMatch(app, /method:\s*"POST"|method:\s*"PUT"|method:\s*"DELETE"/);
});

test("history and performance areas remain honest empty states", () => {
  const app = read("app-prototype/app.js");
  assert.match(app, /No prepared research requests are stored/);
  assert.match(app, /No verified forecast result records are available/);
  assert.match(app, /accuracy remains unreported/i);
});
