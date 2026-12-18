/* OMEGAPLUS selection-slip export.
 * Standalone browser-side port of the existing Omegaplus AI slip presentation flow.
 * It does not call a bookmaker, create a booking code, or place a wager.
 */
(function (root) {
  "use strict";

  const MAX_SELECTIONS = 40;

  function validateSelections(selections, now = Date.now()) {
    if (!Array.isArray(selections) || selections.length === 0) {
      throw new TypeError("Select at least one verified forecast.");
    }
    if (selections.length > MAX_SELECTIONS) {
      throw new RangeError(`A slip cannot exceed ${MAX_SELECTIONS} selections.`);
    }
    const seenFixtures = new Set();
    const seenForecasts = new Set();
    for (const item of selections) {
      if (!item || item.source_status !== "verified") {
        throw new TypeError("Only verified forecast selections can be exported.");
      }
      for (const key of ["forecast_id", "fixture_id", "home_team", "away_team", "competition", "market_label", "selection"]) {
        if (typeof item[key] !== "string" || !item[key].trim()) {
          throw new TypeError(`Selection is missing ${key}.`);
        }
      }
      const kickoff = Date.parse(item.kickoff_at);
      const expiry = Date.parse(item.valid_until);
      if (!Number.isFinite(kickoff) || !Number.isFinite(expiry)) {
        throw new TypeError("Kickoff and forecast expiry must be valid timestamps.");
      }
      if (kickoff <= now) throw new Error(`Fixture has started or finished: ${item.fixture_id}`);
      if (expiry <= now) throw new Error(`Forecast has expired: ${item.forecast_id}`);
      if (seenForecasts.has(item.forecast_id)) throw new Error("Duplicate forecast selection.");
      if (seenFixtures.has(item.fixture_id)) throw new Error("Only one selection per fixture is allowed.");
      seenForecasts.add(item.forecast_id);
      seenFixtures.add(item.fixture_id);
      if (item.decimal_odds != null && (!Number.isFinite(Number(item.decimal_odds)) || Number(item.decimal_odds) <= 1)) {
        throw new TypeError("Decimal odds must be greater than 1.00.");
      }
    }
    return true;
  }

  function combinedOdds(selections) {
    if (selections.some(item => item.decimal_odds == null)) return null;
    return selections.reduce((total, item) => total * Number(item.decimal_odds), 1);
  }

  function roundedRect(ctx, x, y, w, h, r, fill) {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, r);
    ctx.fillStyle = fill;
    ctx.fill();
  }

  function exportJpeg(selections, options = {}) {
    validateSelections(selections);
    const width = 1080;
    const scale = 2;
    const rowHeight = 154;
    const height = 340 + rowHeight * selections.length + 180;
    const canvas = document.createElement("canvas");
    canvas.width = width * scale;
    canvas.height = height * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    ctx.fillStyle = "#eef2f7";
    ctx.fillRect(0, 0, width, height);
    roundedRect(ctx, 24, 24, width - 48, height - 48, 24, "#ffffff");
    roundedRect(ctx, 24, 24, width - 48, 220, 24, "#111c2e");
    ctx.fillStyle = "#b6f36b";
    ctx.font = "800 48px system-ui, sans-serif";
    ctx.fillText("Ω OMEGAPLUS", 64, 100);
    ctx.fillStyle = "#d6dfeb";
    ctx.font = "600 22px system-ui, sans-serif";
    ctx.fillText("MULTI-SELECTION FORECAST SLIP", 66, 150);
    ctx.fillStyle = "#8fa1b9";
    ctx.font = "18px system-ui, sans-serif";
    ctx.fillText(new Date().toLocaleString(), 66, 195);

    let y = 280;
    selections.forEach((item, index) => {
      roundedRect(ctx, 64, y, width - 128, 130, 14, "#f5f7fa");
      ctx.fillStyle = "#172235";
      ctx.font = "700 25px system-ui, sans-serif";
      ctx.fillText(`${index + 1}. ${item.home_team} vs ${item.away_team}`, 88, y + 36, 850);
      ctx.fillStyle = "#526176";
      ctx.font = "18px system-ui, sans-serif";
      ctx.fillText(`${item.competition}  ·  ${item.market_label}`, 88, y + 69, 850);
      ctx.fillStyle = "#172235";
      ctx.font = "600 20px system-ui, sans-serif";
      ctx.fillText(item.selection, 88, y + 105, 700);
      if (item.decimal_odds != null) {
        ctx.textAlign = "right";
        ctx.fillText(`@${Number(item.decimal_odds).toFixed(2)}`, width - 88, y + 105);
        ctx.textAlign = "left";
      }
      y += rowHeight;
    });

    ctx.fillStyle = "#172235";
    ctx.font = "700 24px system-ui, sans-serif";
    ctx.fillText(`Selections: ${selections.length}`, 66, y + 24);
    const odds = combinedOdds(selections);
    ctx.fillText(odds == null ? "Combined odds: unavailable" : `Combined odds: ${odds.toFixed(2)}`, 66, y + 62);
    ctx.fillStyle = "#65748a";
    ctx.font = "16px system-ui, sans-serif";
    ctx.fillText("Forecast ticket only. Not a bookmaker booking code or proof of a placed wager.", 66, y + 105, 900);

    const filename = options.filename || `omegaplus-slip-${new Date().toISOString().slice(0, 10)}.jpg`;
    return new Promise((resolve, reject) => {
      canvas.toBlob(blob => {
        if (!blob) return reject(new Error("JPEG export could not be generated."));
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filename;
        link.click();
        URL.revokeObjectURL(url);
        resolve({ filename, bytes: blob.size, mimeType: blob.type });
      }, "image/jpeg", 0.92);
    });
  }

  root.OmegaPlusSlipExport = Object.freeze({ validateSelections, combinedOdds, exportJpeg });
})(typeof window !== "undefined" ? window : globalThis);
