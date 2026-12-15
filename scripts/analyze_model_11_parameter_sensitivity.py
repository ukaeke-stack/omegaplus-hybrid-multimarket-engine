"""Non-chronological parameter sensitivity diagnostics for MODEL-11.

This script checks regularization perturbations and random 80% subsamples.
It does not evaluate predictions, use chronology, or authorize forecasting.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, math
from collections import defaultdict
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import gammaln
from scipy.stats import spearmanr

def key(value: str) -> str:
    return value.strip().casefold()

def fit(rows: list[dict[str, str]], penalty: float) -> dict:
    teams=sorted({key(r["home_team"]) for r in rows}|{key(r["away_team"]) for r in rows})
    index={team:i for i,team in enumerate(teams)}
    hi=np.fromiter((index[key(r["home_team"])] for r in rows),dtype=np.int32)
    ai=np.fromiter((index[key(r["away_team"])] for r in rows),dtype=np.int32)
    hg=np.fromiter((int(r["home_goals"]) for r in rows),dtype=np.float64)
    ag=np.fromiter((int(r["away_goals"]) for r in rows),dtype=np.float64)
    n=len(rows); k=len(teams); mean=(hg.sum()+ag.sum())/(2*n)
    constant=float((gammaln(hg+1).sum()+gammaln(ag+1).sum())/n)
    def objective(p):
        intercept,home=p[:2]; attack=p[2:2+k]; defence=p[2+k:]
        eh=intercept+home+attack[hi]-defence[ai]
        ea=intercept+attack[ai]-defence[hi]
        if np.any(eh < -8) or np.any(eh > math.log(50)) or np.any(ea < -8) or np.any(ea > math.log(50)):
            return 1e100,np.zeros_like(p)
        rh=np.exp(eh); ra=np.exp(ea); xh=(rh-hg)/n; xa=(ra-ag)/n
        loss=float((rh.sum()-np.dot(hg,eh)+ra.sum()-np.dot(ag,ea))/n+constant+0.5*penalty*np.dot(p[2:],p[2:]))
        grad=np.zeros_like(p); grad[0]=xh.sum()+xa.sum(); grad[1]=xh.sum()
        grad[2:2+k]=np.bincount(hi,weights=xh,minlength=k)+np.bincount(ai,weights=xa,minlength=k)+penalty*attack
        grad[2+k:]=-np.bincount(ai,weights=xh,minlength=k)-np.bincount(hi,weights=xa,minlength=k)+penalty*defence
        return loss,grad
    initial=np.zeros(2+2*k); initial[0]=math.log(mean); initial[1]=0.1
    result=minimize(objective,initial,method="L-BFGS-B",jac=True,options={"maxiter":2000,"ftol":1e-7,"gtol":1e-7})
    grad=float(np.linalg.norm(result.jac))
    if not result.success and grad>1e-6: raise RuntimeError(f"{result.message}; gradient={grad}")
    return {"teams":teams,"attack":dict(zip(teams,result.x[2:2+k])),"defence":dict(zip(teams,result.x[2+k:])),"home_advantage":float(result.x[1]),"gradient_norm":grad}

def rho(a,b):
    if len(a)<2:return 1.0
    return float(spearmanr(a,b).statistic)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input",type=Path,required=True)
    ap.add_argument("--baseline",type=Path,required=True)
    ap.add_argument("--expected-canonical-sha256",required=True)
    ap.add_argument("--output",type=Path,required=True)
    args=ap.parse_args()
    digest=hashlib.sha256(args.input.read_bytes()).hexdigest()
    if digest!=args.expected_canonical_sha256: raise ValueError("canonical snapshot checksum mismatch")
    baseline=json.loads(args.baseline.read_text())
    if baseline["canonical_snapshot_sha256"]!=digest: raise ValueError("baseline and input snapshot differ")
    grouped=defaultdict(list)
    with args.input.open(encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            if row["upstream_licence"].strip().casefold()=="cc0-1.0":
                grouped[row["competition_id"]].append(row)
    models={m["competition_id"]:m for m in baseline["models"]}
    detail=[]; subsample=[]; seeds=(11,29,47); penalties=(0.01,0.05,0.2,1.0)
    for comp,rows in sorted(grouped.items()):
        if comp not in models: continue
        base=models[comp]; fits={p:fit(rows,p) for p in penalties}
        for penalty,m in fits.items():
            common=[t for t in m["teams"] if t in base["attack"]]
            detail.append({"competition_id":comp,"competition":base["competition_name"],"rows":len(rows),"teams":len(common),"regularization":penalty,
                "attack_rank_spearman":rho([m["attack"][t] for t in common],[base["attack"][t] for t in common]),
                "defence_rank_spearman":rho([m["defence"][t] for t in common],[base["defence"][t] for t in common]),
                "median_abs_attack_delta":float(np.median([abs(m["attack"][t]-base["attack"][t]) for t in common])),
                "median_abs_defence_delta":float(np.median([abs(m["defence"][t]-base["defence"][t]) for t in common])),
                "home_advantage":m["home_advantage"],"gradient_norm":m["gradient_norm"]})
        for seed in seeds:
            rng=np.random.default_rng(seed); take=np.sort(rng.choice(len(rows),size=max(20,int(.8*len(rows))),replace=False))
            subset=[rows[int(i)] for i in take]; m=fit(subset,0.05)
            common=[t for t in m["teams"] if t in base["attack"]]
            subsample.append({"competition_id":comp,"competition":base["competition_name"],"seed":seed,"sample_rows":len(subset),"full_rows":len(rows),
                "attack_rank_spearman":rho([m["attack"][t] for t in common],[base["attack"][t] for t in common]),
                "defence_rank_spearman":rho([m["defence"][t] for t in common],[base["defence"][t] for t in common]),
                "median_abs_attack_delta":float(np.median([abs(m["attack"][t]-base["attack"][t]) for t in common])),
                "median_abs_defence_delta":float(np.median([abs(m["defence"][t]-base["defence"][t]) for t in common]))})
    report={"analysis":"unordered historical parameter sensitivity","source_archive_sha256":baseline["source_archive_sha256"],
        "canonical_snapshot_sha256":digest,"baseline_fit_artifact_sha256":baseline["fit_artifact_sha256"],
        "competitions_analyzed":len(models),"regularization_penalties":list(penalties),"random_80pct_seeds":list(seeds),
        "regularization_details":detail,"random_subsample_details":subsample,
        "chronology_used":False,"benchmark_eligible":False,"forecasting_authorized":False,"production_authorized":False,
        "interpretation":"Parameter stability only; not chronological validation or predictive performance."}
    payload=json.dumps(report,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    report["report_sha256"]=hashlib.sha256(payload).hexdigest()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n")
    print(json.dumps({"output":str(args.output),"competitions":len(models),"regularization_fits":len(detail),"subsample_fits":len(subsample),"report_sha256":report["report_sha256"]},indent=2))
if __name__=="__main__": main()
