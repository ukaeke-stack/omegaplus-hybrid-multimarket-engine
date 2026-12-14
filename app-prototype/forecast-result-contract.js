/* Provisional APP-19 forecast-result contract validator. Pure; no network calls. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.ForecastResultContract = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const isRecord = v => v !== null && typeof v === "object" && !Array.isArray(v);
  const nonEmpty = (v, max = 128) => typeof v === "string" && v.trim().length > 0 && v.length <= max;
  const date = v => typeof v === "string" && Number.isFinite(Date.parse(v)) && /^\d{4}-\d{2}-\d{2}T/.test(v);
  const unit = v => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1;
  const onlyKeys = (v, keys) => Object.keys(v).every(k => keys.includes(k));
  function validateForecastResult(value) {
    const errors = [];
    const fail = (path, code) => errors.push({ path, code });
    if (!isRecord(value)) return { valid:false, errors:[{path:"$",code:"object_required"}] };
    if (!onlyKeys(value,["schema_version","result_id","request_id","generated_at","model","forecasts","provenance","warnings"])) fail("$","unsupported_property");
    if (value.schema_version !== "1.0") fail("$.schema_version","unsupported_version");
    for (const key of ["result_id","request_id"]) if (!nonEmpty(value[key])) fail("$."+key,"non_empty_string_required");
    if (!date(value.generated_at)) fail("$.generated_at","date_time_required");
    const model=value.model;
    if (!isRecord(model) || !onlyKeys(model,["name","version","calibration"]) || !nonEmpty(model.name,100) || !nonEmpty(model.version,80)) fail("$.model","invalid_model_metadata");
    else {
      const c=model.calibration;
      if (!isRecord(c) || !onlyKeys(c,["status","method","reference_dataset","calibrated_at"]) || !["calibrated","uncalibrated","unknown"].includes(c.status)) fail("$.model.calibration","invalid_calibration_metadata");
      else {
        if (c.method !== undefined && (typeof c.method !== "string" || c.method.length>120)) fail("$.model.calibration.method","invalid_method");
        if (c.reference_dataset !== undefined && (typeof c.reference_dataset !== "string" || c.reference_dataset.length>160)) fail("$.model.calibration.reference_dataset","invalid_reference_dataset");
        if (c.calibrated_at !== undefined && !date(c.calibrated_at)) fail("$.model.calibration.calibrated_at","date_time_required");
        if (c.status === "calibrated" && (!nonEmpty(c.method,120) || !nonEmpty(c.reference_dataset,160) || !date(c.calibrated_at))) fail("$.model.calibration","calibration_evidence_required");
      }
    }
    if (!Array.isArray(value.forecasts) || value.forecasts.length===0) fail("$.forecasts","non_empty_array_required");
    else {
      const fixtureIds=new Set();
      value.forecasts.forEach((f,i)=>{
        const p="$.forecasts["+i+"]";
        if (!isRecord(f) || !onlyKeys(f,["fixture_id","markets"]) || !nonEmpty(f.fixture_id) || !Array.isArray(f.markets) || !f.markets.length) { fail(p,"invalid_fixture_forecast"); return; }
        if (fixtureIds.has(f.fixture_id)) fail(p+".fixture_id","duplicate_fixture_id");
        fixtureIds.add(f.fixture_id);
        const marketKeys=new Set();
        f.markets.forEach((m,j)=>{
          const q=p+".markets["+j+"]";
          if (!isRecord(m) || !onlyKeys(m,["market_key","selected_outcome_key","outcomes","confidence","uncertainty"]) || !nonEmpty(m.market_key,80) || !Array.isArray(m.outcomes) || m.outcomes.length<2) { fail(q,"invalid_market_forecast"); return; }
          if (marketKeys.has(m.market_key)) fail(q+".market_key","duplicate_market_key");
          marketKeys.add(m.market_key);
          const outcomes=new Set(); let sum=0;
          m.outcomes.forEach((o,k)=>{
            if (!isRecord(o) || !onlyKeys(o,["key","probability"]) || !nonEmpty(o.key,80) || !unit(o.probability)) fail(q+".outcomes["+k+"]","invalid_outcome_probability");
            else { if(outcomes.has(o.key)) fail(q+".outcomes["+k+"].key","duplicate_outcome_key"); outcomes.add(o.key); sum+=o.probability; }
          });
          if (Math.abs(sum-1)>0.0001) fail(q+".outcomes","probabilities_must_sum_to_one");
          if (m.selected_outcome_key !== undefined && (!nonEmpty(m.selected_outcome_key,80) || !outcomes.has(m.selected_outcome_key))) fail(q+".selected_outcome_key","selected_outcome_not_found");
          if (m.confidence !== undefined && (!isRecord(m.confidence) || !onlyKeys(m.confidence,["score","basis"]) || !unit(m.confidence.score) || !["calibrated_probability","model_ensemble","heuristic","unavailable"].includes(m.confidence.basis))) fail(q+".confidence","invalid_confidence_metadata");
          if (!isRecord(m.uncertainty) || !onlyKeys(m.uncertainty,["level","explanation","interval"]) || !["low","medium","high","unknown"].includes(m.uncertainty.level) || typeof m.uncertainty.explanation!=="string" || m.uncertainty.explanation.length>1000) fail(q+".uncertainty","invalid_uncertainty");
          else if(m.uncertainty.interval!==undefined) {
            const it=m.uncertainty.interval;
            if(!isRecord(it)||!onlyKeys(it,["lower","upper"])||!unit(it.lower)||!unit(it.upper)||it.lower>it.upper) fail(q+".uncertainty.interval","invalid_interval");
          }
        });
      });
    }
    const prov=value.provenance;
    if (!isRecord(prov) || !onlyKeys(prov,["sources","data_as_of"]) || !Array.isArray(prov.sources) || !date(prov.data_as_of)) fail("$.provenance","invalid_provenance");
    else prov.sources.forEach((s,i)=>{
      if(!isRecord(s)||!onlyKeys(s,["source_id","source_type","retrieved_at"])||!nonEmpty(s.source_id,160)||!["fixture_provider","statistics_provider","team_news","manual","other"].includes(s.source_type)||(s.retrieved_at!==undefined&&!date(s.retrieved_at))) fail("$.provenance.sources["+i+"]","invalid_source");
    });
    if(value.warnings!==undefined&&(!Array.isArray(value.warnings)||value.warnings.some(w=>typeof w!=="string"||w.length>500))) fail("$.warnings","invalid_warnings");
    return {valid:errors.length===0,errors};
  }
  return Object.freeze({validateForecastResult});
});