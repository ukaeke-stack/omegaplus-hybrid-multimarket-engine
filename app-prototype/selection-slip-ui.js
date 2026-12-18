/* OMEGAPLUS verified forecast selection workspace.
 * Receives normalized records from the real forecast-result renderer.
 * It never promotes fixture samples or unverified results into a slip.
 */
(function (root) {
  "use strict";
  const state = new Map();
  const required = ["forecast_id","fixture_id","home_team","away_team","competition","market_label","selection","kickoff_at","valid_until"];
  const byId = id => document.getElementById(id);
  const esc = value => String(value).replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  function normalize(record) {
    if (!record || record.source_status !== "verified") throw new Error("Only verified forecast results can be added.");
    for (const key of required) if (typeof record[key] !== "string" || !record[key].trim()) throw new Error("Verified forecast is missing " + key + ".");
    if (!Number.isFinite(Date.parse(record.kickoff_at)) || !Number.isFinite(Date.parse(record.valid_until))) throw new Error("Forecast timestamps are invalid.");
    if (Date.parse(record.kickoff_at) <= Date.now()) throw new Error("The fixture has already started.");
    if (Date.parse(record.valid_until) <= Date.now()) throw new Error("The forecast has expired.");
    if (record.decimal_odds != null && (!Number.isFinite(Number(record.decimal_odds)) || Number(record.decimal_odds) <= 1)) throw new Error("Forecast odds are invalid.");
    return Object.freeze({...record});
  }
  function mount() {
    const builder = byId("view-builder");
    if (!builder || byId("verified-slip-workspace")) return;
    const panel = document.createElement("section");
    panel.id = "verified-slip-workspace";
    panel.className = "verified-slip-workspace";
    panel.setAttribute("aria-labelledby","verified-slip-title");
    panel.innerHTML = '<div class="section-heading"><div><h2 id="verified-slip-title">Verified forecast slip</h2><p>Only live, verified forecast results can be added. Sample fixtures are excluded.</p></div><span class="tag">FORECASTS ONLY</span></div><div id="verified-slip-items" class="verified-slip-items"><div class="empty-state">No verified forecasts selected.</div></div><div class="verified-slip-footer"><div><b id="verified-slip-count">0 selections</b><span id="verified-slip-odds">Combined odds unavailable</span></div><div class="verified-slip-actions"><button type="button" class="button button-secondary" id="verified-slip-clear">Clear slip</button><button type="button" class="button button-primary" id="verified-slip-jpeg" disabled>Download JPG</button></div></div><div id="verified-slip-feedback" class="request-status" role="status" aria-live="polite">Waiting for verified forecast results.</div>';
    builder.insertBefore(panel, builder.firstChild);
    byId("verified-slip-clear").addEventListener("click", () => { state.clear(); render(); feedback("Slip cleared."); });
    byId("verified-slip-jpeg").addEventListener("click", async () => {
      try {
        if (!root.OmegaPlusSlipExport) throw new Error("JPEG exporter is not loaded.");
        const result = await root.OmegaPlusSlipExport.exportJpeg([...state.values()]);
        feedback("JPEG exported: " + result.filename);
      } catch (error) { feedback(error.message, true); }
    });
    render();
  }
  function feedback(message, error=false) {
    const node=byId("verified-slip-feedback"); if (!node) return;
    node.textContent=message; node.classList.toggle("blocked",error);
  }
  function render() {
    const list=byId("verified-slip-items"); if (!list) return;
    const items=[...state.values()];
    list.innerHTML=items.length ? items.map(item => '<article class="verified-slip-item"><div><b>'+esc(item.home_team)+' vs '+esc(item.away_team)+'</b><small>'+esc(item.competition)+' · '+esc(item.market_label)+'</small><span>'+esc(item.selection)+'</span></div><button type="button" class="text-button" data-remove-forecast="'+esc(item.forecast_id)+'" aria-label="Remove '+esc(item.home_team)+' vs '+esc(item.away_team)+'">Remove</button></article>').join("") : '<div class="empty-state">No verified forecasts selected.</div>';
    list.querySelectorAll("[data-remove-forecast]").forEach(button => button.addEventListener("click", () => { state.delete(button.dataset.removeForecast); render(); }));
    byId("verified-slip-count").textContent=items.length+" selection"+(items.length===1?"":"s");
    const odds=root.OmegaPlusSlipExport ? root.OmegaPlusSlipExport.combinedOdds(items) : null;
    byId("verified-slip-odds").textContent=odds==null?"Combined odds unavailable":"Combined odds "+odds.toFixed(2);
    byId("verified-slip-jpeg").disabled=items.length===0;
  }
  function addVerifiedForecast(record) {
    const item=normalize(record);
    if (state.has(item.forecast_id)) throw new Error("This forecast is already in the slip.");
    if ([...state.values()].some(existing=>existing.fixture_id===item.fixture_id)) throw new Error("Only one selection per fixture is allowed.");
    if (state.size>=40) throw new Error("A slip cannot exceed 40 selections.");
    state.set(item.forecast_id,item); render(); feedback("Verified forecast added.");
    return {count:state.size,forecast_id:item.forecast_id};
  }
  function removeForecast(id) { const removed=state.delete(id); render(); return removed; }
  function getSelections() { return [...state.values()]; }
  if (document.readyState==="loading") document.addEventListener("DOMContentLoaded",mount,{once:true}); else mount();
  root.OmegaPlusSelectionSlip=Object.freeze({addVerifiedForecast,removeForecast,getSelections,refresh:render});
})(typeof window!=="undefined"?window:globalThis);
