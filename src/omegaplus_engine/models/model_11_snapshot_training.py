"""Non-chronological, research-only MODEL-11 fitting from licensed WFD snapshots.

This path deliberately ignores match dates and result-publication timestamps. It
can estimate static competition/team goal rates from an unordered historical
snapshot, but it cannot support rolling features, temporal validation,
backtesting, forecasting authorization, benchmark eligibility or production.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import re
from typing import Iterable

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
from omegaplus_engine.models.attack_defence_expected_goals import _key

_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class UnorderedHistoricalModel11:
    """Experimental parameter fit with no chronology or downstream authority."""

    source_release_sha256: str
    canonical_snapshot_sha256: str
    dataset_fingerprint: str
    competition_id: str
    competition_name: str
    intercept: float
    home_advantage: float
    attack: dict[str, float]
    defence: dict[str, float]
    training_rows: int
    excluded_unapproved_rows: int
    approved_licences: tuple[str, ...]
    regularization: float
    iterations: int
    objective_per_match: float
    gradient_norm: float
    optimizer_success: bool
    converged: bool
    chronology_used: bool = False
    benchmark_eligible: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False
    optimizer: str = "scipy_lbfgsb"

    def estimate_fixture_rates(self, *, home_team: str, away_team: str) -> dict[str, object]:
        """Return experimental expected-goals rates, not an authorized forecast."""
        home, away = _key(home_team), _key(away_team)
        if not home or not away or home == away:
            raise ValueError("home_team and away_team must be distinct non-empty names")
        eta_home = self.intercept + self.home_advantage + self.attack.get(home, 0.0) - self.defence.get(away, 0.0)
        eta_away = self.intercept + self.attack.get(away, 0.0) - self.defence.get(home, 0.0)
        if not -8.0 <= eta_home <= math.log(50.0) or not -8.0 <= eta_away <= math.log(50.0):
            raise ArithmeticError("estimated rate is outside the validated numerical range")
        return {
            "home_expected_goals": math.exp(eta_home),
            "away_expected_goals": math.exp(eta_away),
            "method": "model_11_unordered_historical_snapshot",
            "dataset_fingerprint": self.dataset_fingerprint,
            "benchmark_eligible": False,
            "forecasting_authorized": False,
            "production_authorized": False,
            "warning": "Experimental in-sample rate estimate; not a validated match forecast.",
        }

    def infer_fixture_markets(self, *, home_team: str, away_team: str) -> dict[str, object]:
        """Derive experimental score probabilities under an independent-Poisson assumption.

        This is a research diagnostic only. It is not calibrated, chronologically
        validated, benchmark-eligible, or authorized for real-world forecasting.
        """
        home, away = _key(home_team), _key(away_team)
        if home not in self.attack or away not in self.attack:
            missing = [name for name, key in ((home_team, home), (away_team, away)) if key not in self.attack]
            raise ValueError(f"both teams must exist in this competition fit; unknown teams: {missing}")
        rates = self.estimate_fixture_rates(home_team=home_team, away_team=away_team)
        home_rate = float(rates["home_expected_goals"])
        away_rate = float(rates["away_expected_goals"])
        home_pmf, home_tail = _poisson_pmf_until_tail(home_rate)
        away_pmf, away_tail = _poisson_pmf_until_tail(away_rate)
        mass = sum(home_pmf) * sum(away_pmf)
        if not math.isfinite(mass) or mass <= 0:
            raise ArithmeticError("score probability grid has invalid total mass")
        home_win = draw = away_win = btts = over_25 = 0.0
        scorelines = []
        for home_goals, p_home in enumerate(home_pmf):
            for away_goals, p_away in enumerate(away_pmf):
                probability = p_home * p_away
                if home_goals > away_goals:
                    home_win += probability
                elif home_goals == away_goals:
                    draw += probability
                else:
                    away_win += probability
                if home_goals > 0 and away_goals > 0:
                    btts += probability
                if home_goals + away_goals >= 3:
                    over_25 += probability
                scorelines.append({
                    "score": f"{home_goals}-{away_goals}",
                    "probability": probability / mass,
                })
        scorelines.sort(key=lambda item: (-float(item["probability"]), str(item["score"])))
        return {
            "home_team": home_team,
            "away_team": away_team,
            "home_expected_goals": home_rate,
            "away_expected_goals": away_rate,
            "markets": {
                "home_win": home_win / mass,
                "draw": draw / mass,
                "away_win": away_win / mass,
                "both_teams_to_score_yes": btts / mass,
                "over_2_5_goals": over_25 / mass,
            },
            "top_scorelines": scorelines[:5],
            "probability_method": "independent_poisson",
            "dataset_fingerprint": self.dataset_fingerprint,
            "joint_tail_probability_upper_bound": min(1.0, home_tail + away_tail),
            "benchmark_eligible": False,
            "forecasting_authorized": False,
            "production_authorized": False,
            "warning": (
                "Experimental in-sample probabilities only. Independence and parameter "
                "calibration are unvalidated; not a real-world match forecast."
            ),
        }



def _poisson_pmf_until_tail(rate: float, tail_tolerance: float = 1e-12) -> tuple[list[float], float]:
    """Return a finite Poisson PMF and a conservative omitted-tail bound."""
    if not math.isfinite(rate) or rate <= 0:
        raise ValueError("Poisson rate must be finite and positive")
    probability = math.exp(-rate)
    values = [probability]
    cumulative = probability
    goals = 0
    while 1.0 - cumulative > tail_tolerance and goals < 512:
        goals += 1
        probability *= rate / goals
        values.append(probability)
        cumulative += probability
    if 1.0 - cumulative > tail_tolerance:
        raise ArithmeticError("Poisson tail did not converge within 512 goals")
    return values, max(0.0, 1.0 - cumulative)


def _normalise_licence(value: str) -> str:
    return " ".join(value.strip().casefold().replace("_", " ").split())


def fit_model_11_unordered_historical_snapshot(
    records: Iterable[WorldFootballDatabaseRecord],
    *,
    source_release_sha256: str,
    canonical_snapshot_sha256: str,
    competition_id: str,
    approved_training_licences: Iterable[str],
    regularization: float = 0.05,
    max_iterations: int = 2000,
    tolerance: float = 1e-7,
    minimum_rows: int = 20,
) -> UnorderedHistoricalModel11:
    """Fit one competition without using dates or publication-availability times.

    Exact row-level licence terms must be explicitly allowlisted by the caller.
    Rows outside that allowlist are counted and excluded. No date field is read:
    date-only and unknown-date rows are treated identically for this static fit.
    """
    if not isinstance(source_release_sha256, str) or _SHA256.fullmatch(source_release_sha256.lower()) is None:
        raise ValueError("source_release_sha256 must be a 64-character SHA-256 digest")
    if not isinstance(canonical_snapshot_sha256, str) or _SHA256.fullmatch(canonical_snapshot_sha256.lower()) is None:
        raise ValueError("canonical_snapshot_sha256 must be a 64-character SHA-256 digest")
    if not isinstance(competition_id, str) or not competition_id.strip():
        raise ValueError("competition_id must be a non-empty string")
    if isinstance(regularization, bool) or not isinstance(regularization, (int, float)) or not math.isfinite(regularization) or regularization < 1e-8:
        raise ValueError("regularization must be finite and >= 1e-8")
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(tolerance) or tolerance < 1e-12:
        raise ValueError("tolerance must be finite and >= 1e-12")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 20:
        raise ValueError("minimum_rows must be an integer >= 20")

    if isinstance(approved_training_licences, (str, bytes)):
        raise ValueError("approved_training_licences must be an iterable of exact licence strings")
    approved = tuple(sorted({
        _normalise_licence(item)
        for item in approved_training_licences
        if isinstance(item, str) and item.strip()
    }))
    if not approved:
        raise PermissionError("an explicit non-empty row-level training licence allowlist is required")

    supplied = list(records)
    if not supplied:
        raise ValueError("historical snapshot contains no records")
    if any(not isinstance(row, WorldFootballDatabaseRecord) for row in supplied):
        raise ValueError("records must contain WorldFootballDatabaseRecord values")
    ids = [row.match_id for row in supplied]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate match_id values are not allowed")

    competition = competition_id.strip()
    candidates = [row for row in supplied if row.competition_id == competition]
    rows = sorted(
        (row for row in candidates if _normalise_licence(row.upstream_licence) in approved),
        key=lambda row: row.match_id,
    )
    excluded = len(candidates) - len(rows)
    if len(rows) < minimum_rows:
        raise ValueError(
            f"at least {minimum_rows} licensed rows are required for this competition; "
            f"found {len(rows)} approved and {excluded} excluded by licence"
        )
    teams = sorted({_key(row.home_team) for row in rows} | {_key(row.away_team) for row in rows})
    if len(teams) < 4:
        raise ValueError("at least four distinct teams are required for identifiable team effects")
    if any(not _key(row.home_team) or not _key(row.away_team) or _key(row.home_team) == _key(row.away_team) for row in rows):
        raise ValueError("each training row must contain two distinct non-empty teams")
    if any(isinstance(row.home_goals, bool) or isinstance(row.away_goals, bool)
           or not isinstance(row.home_goals, int) or not isinstance(row.away_goals, int)
           or row.home_goals < 0 or row.away_goals < 0 for row in rows):
        raise ValueError("goal counts must be non-negative integers")

    try:
        import numpy as np
        from scipy.optimize import minimize
        from scipy.special import gammaln
    except ImportError as exc:
        raise RuntimeError(
            "MODEL-11 snapshot fitting requires the optional training dependencies: "
            "install omegaplus-hybrid-engine[training]"
        ) from exc

    team_index = {team: index for index, team in enumerate(teams)}
    home_idx = np.fromiter((team_index[_key(row.home_team)] for row in rows), dtype=np.int32)
    away_idx = np.fromiter((team_index[_key(row.away_team)] for row in rows), dtype=np.int32)
    home_goals = np.fromiter((row.home_goals for row in rows), dtype=np.float64)
    away_goals = np.fromiter((row.away_goals for row in rows), dtype=np.float64)
    count = len(teams)
    n = len(rows)
    mean_goals = float((home_goals.sum() + away_goals.sum()) / (2 * n))
    if mean_goals <= 0:
        raise ValueError("training data must contain goals")
    constant = float((gammaln(home_goals + 1).sum() + gammaln(away_goals + 1).sum()) / n)

    def objective(params):
        intercept, home_advantage = params[0], params[1]
        attack = params[2:2 + count]
        defence = params[2 + count:]
        eta_home = intercept + home_advantage + attack[home_idx] - defence[away_idx]
        eta_away = intercept + attack[away_idx] - defence[home_idx]
        if (
            np.any(eta_home < -8.0) or np.any(eta_home > math.log(50.0))
            or np.any(eta_away < -8.0) or np.any(eta_away > math.log(50.0))
        ):
            return 1e100, np.zeros_like(params)
        rate_home = np.exp(eta_home)
        rate_away = np.exp(eta_away)
        loss = float(
            (rate_home.sum() - np.dot(home_goals, eta_home)
             + rate_away.sum() - np.dot(away_goals, eta_away)) / n
            + constant
        )
        loss += 0.5 * float(regularization) * float(np.dot(params[2:], params[2:]))
        error_home = (rate_home - home_goals) / n
        error_away = (rate_away - away_goals) / n
        gradient = np.zeros_like(params)
        gradient[0] = error_home.sum() + error_away.sum()
        gradient[1] = error_home.sum()
        gradient[2:2 + count] = (
            np.bincount(home_idx, weights=error_home, minlength=count)
            + np.bincount(away_idx, weights=error_away, minlength=count)
            + float(regularization) * attack
        )
        gradient[2 + count:] = (
            -np.bincount(away_idx, weights=error_home, minlength=count)
            - np.bincount(home_idx, weights=error_away, minlength=count)
            + float(regularization) * defence
        )
        return loss, gradient

    initial = np.zeros(2 + 2 * count, dtype=np.float64)
    initial[0] = math.log(mean_goals)
    initial[1] = 0.1
    result = minimize(
        objective,
        initial,
        method="L-BFGS-B",
        jac=True,
        options={"maxiter": max_iterations, "ftol": tolerance, "gtol": tolerance},
    )
    if not result.success and np.linalg.norm(result.jac, ord=2) > tolerance * 10:
        raise RuntimeError(f"MODEL-11 snapshot optimizer did not converge: {result.message}")
    if not np.all(np.isfinite(result.x)) or not math.isfinite(float(result.fun)):
        raise ArithmeticError("MODEL-11 snapshot optimizer returned non-finite parameters")

    team_count = len(teams)
    fingerprint_payload = {
        "source_release_sha256": source_release_sha256.lower(),
        "canonical_snapshot_sha256": canonical_snapshot_sha256.lower(),
        "competition_id": competition,
        "approved_licences": approved,
        "training_match_ids": [row.match_id for row in rows],
        "training_rows": len(rows),
        "model": "model-11-unordered-historical-snapshot-v1",
        "regularization": float(regularization),
        "optimizer": "scipy_lbfgsb",
    }
    fingerprint = hashlib.sha256(
        json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return UnorderedHistoricalModel11(
        source_release_sha256=source_release_sha256.lower(),
        canonical_snapshot_sha256=canonical_snapshot_sha256.lower(),
        dataset_fingerprint=fingerprint,
        competition_id=competition,
        competition_name=rows[0].competition_name,
        intercept=float(result.x[0]),
        home_advantage=float(result.x[1]),
        attack=dict(zip(teams, result.x[2:2 + team_count].tolist(), strict=True)),
        defence=dict(zip(teams, result.x[2 + team_count:].tolist(), strict=True)),
        training_rows=len(rows),
        excluded_unapproved_rows=excluded,
        approved_licences=approved,
        regularization=float(regularization),
        iterations=int(result.nit),
        objective_per_match=float(result.fun),
        gradient_norm=float(np.linalg.norm(result.jac, ord=2)),
        optimizer_success=bool(result.success),
        converged=True,
    )
