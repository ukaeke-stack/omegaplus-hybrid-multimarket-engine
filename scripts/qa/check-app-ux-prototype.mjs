import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const html = await readFile(new URL("../../prototypes/app-ux-v1/index.html", import.meta.url), "utf8");

function section(id) {
  const escaped = id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return html.match(new RegExp(`<section\\b[^>]*\\bid=["']${escaped}["'][^>]*>([\\s\\S]*?)</section>`))?.[1] ?? "";
}

// Core destinations must exist and be reachable from the navigation model.
for (const id of ["home", "fixtures", "predictions", "builder", "command", "reports", "performance", "more", "settings"]) {
  assert.match(html, new RegExp(`<section\\b[^>]*\\bid=["']${id}["']`), `Missing page section: ${id}`);
}
for (const id of ["home", "fixtures", "predictions", "command", "more"]) {
  assert.match(html, new RegExp(`data-page=["']${id}["']`), `Missing mobile/primary nav entry: ${id}`);
}
for (const id of ["builder", "reports", "performance", "settings"]) {
  assert.ok(section("more").includes(`data-go="${id}"`), `More hub does not link to ${id}`);
}

// Fixture filters must participate in filtering and rerender on user changes.
assert.match(html, /const q=.*?st=document\.getElementById\(["']status["']\)\.value/s);
assert.match(html, /!st\|\|x\.f\.status===st/, "Status selection is not applied to fixture filtering");
assert.match(html, /getElementById\(["']status["']\)\.addEventListener\(["']change["'],renderFixtures\)/);

// Keep the demo boundary explicit and prevent accidental live-serving claims.
assert.match(html, /DEMO DATA/);
assert.match(html, /No server request was sent/);
assert.doesNotMatch(html, /fetch\s*\(|XMLHttpRequest|WebSocket/);

console.log("OMEGAPLUS UX prototype structural checks passed.");
