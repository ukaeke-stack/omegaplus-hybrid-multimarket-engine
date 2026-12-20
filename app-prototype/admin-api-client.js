/* Read-only Admin API session probe. No identity or privilege data is accepted from the browser. */
(() => {
  "use strict";
  const state = { checked:false, status:"not_checked", session:null, roles:null, assignments:null, audit:null, detail:"No request has been made." };
  const base = () => {
    const meta = document.querySelector('meta[name="omegaplus-admin-api-base"]');
    const value = meta && meta.content ? meta.content.trim() : "";
    if (!value) return "";
    try {
      const parsed = new URL(value, window.location.origin);
      if (parsed.origin !== window.location.origin || parsed.username || parsed.password || parsed.search || parsed.hash) return "";
      return parsed.pathname.replace(/\/$/, "");
    } catch (_) {
      return "";
    }
  };
  const accountId = () => {
    const meta = document.querySelector('meta[name="omegaplus-admin-account-id"]');
    return meta && meta.content ? meta.content.trim() : "";
  };
  async function get(path) {
    const response = await fetch(base() + "/v1/admin" + path, {
      method:"GET",
      credentials:"same-origin",
      cache:"no-store",
      headers:{Accept:"application/json","X-Account-ID":accountId()}
    });
    let payload = null;
    try { payload = await response.json(); } catch (_) {}
    if (!response.ok) {
      const error = new Error(response.status === 401 ? "No authenticated administrator session." : response.status === 403 ? "Session lacks permission for this read." : "Admin API request failed (" + response.status + ").");
      error.status = response.status;
      throw error;
    }
    return payload && Object.prototype.hasOwnProperty.call(payload, "data") ? payload.data : payload;
  }
  async function refresh() {
    state.checked = true;
    state.session = state.roles = state.assignments = state.audit = null;
    if (!base() || !accountId()) {
      state.status = "not_configured";
      state.detail = "Admin API base URL or account scope is not configured. No request was sent.";
      return state;
    }
    try {
      state.session = await get("/session");
      state.status = "authenticated";
      state.detail = "Authenticated server-side session confirmed. Read-only API checks in progress.";
      const results = await Promise.allSettled([
        get("/roles"),
        get("/roles/assignments"),
        get("/audit/events")
      ]);
      state.roles = results[0].status === "fulfilled" ? results[0].value : null;
      state.assignments = results[1].status === "fulfilled" ? results[1].value : null;
      state.audit = results[2].status === "fulfilled" ? results[2].value : null;
      const blocked = results.filter((result) => result.status === "rejected").length;
      state.detail = blocked ? "Session verified. " + blocked + " read endpoint(s) unavailable or denied; no privileged action was attempted." : "Session verified. Role, assignment and audit read endpoints responded.";
    } catch (error) {
      state.status = error.status === 401 ? "unauthenticated" : error.status === 403 ? "permission_limited" : "unavailable";
      state.detail = error.message || "Admin API unavailable.";
    }
    return state;
  }
  window.OmegaAdminApiClient = Object.freeze({refresh, snapshot:() => ({...state})});
})();