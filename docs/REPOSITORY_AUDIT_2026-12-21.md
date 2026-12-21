# Repository audit — 2026-12-21

## Scope and evidence

This is a source-tree and GitHub-state audit of the canonical repository, not a local execution of the test suite.

- Repository: `ukaeke-stack/omegaplus-hybrid-multimarket-engine`
- Audited default-branch commit: `4c4a8282a7ade9690d1bb3d40e0d9d91e36fd7e3`
- Recursive tree: 230 entries, 214 files; 94 files under `src/`, 76 under `tests/`, 35 under `docs/`, and one audit script under `scripts/`.
- The default branch is `main`; repository metadata reports 530 open issues.
- The open-PR endpoint returned 100 entries (its requested page size). This is a lower bound, not a complete count. The visible queue contains many concurrent draft PRs touching MODEL-12 polling, result evidence, provider integrity, app/admin APIs, validation and model artifacts.
- Latest inspected CI runs include a successful Python CI run for architecture PR #765. Recent Python CI runs for PR #758 (lease-fenced result poll worker) and PR #764 (nullable poll-ledger timestamps) failed at the pytest step; the public run metadata inspected here does not expose the failing assertion or traceback. PR #763's inspected Python CI run succeeded. The WFD readiness workflow was skipped on these PRs because its workflow condition is scoped to a dedicated branch.

## Component disposition

The following decisions are provisional and evidence-based. They are not a blanket rewrite mandate.

| Area | Evidence in tree | Decision | Reason / next action |
|---|---|---|---|
| Canonical match schema v2 | `data/schema_v2.py`; `tests/test_schema_v2.py`; schema documentation | **Retain; extend carefully** | Explicit date precision, optional kickoff, row-level upstream provenance and rejection of date-only rows from kickoff-ordered features are aligned with leakage controls. Do not backfill invented kickoff or publication timestamps. |
| Append-only observation and raw-evidence capture | `data/observation_ledger.py`, `data/ingest_evidence.py`, source registry and associated tests | **Retain; consolidate interfaces** | Raw payload hashing, append-only storage, bounded response metadata and chronology checks are useful foundations. Audit overlapping ledgers before adding another store. |
| Provider adapters and source acquisition | API-Football/WFD adapters, provider contracts, acquisition workers and tests | **Refactor behind stable contracts** | Keep provider-specific parsing separate from canonical evidence. Every provider needs explicit rights/approval, timestamp semantics, coverage and correction handling before training use. |
| Fixture/result identity and reconciliation | fixture/result stores, mapping, reconciliation and verification modules | **Retain; harden** | Exact identity and conflict handling are prerequisites. Fuzzy matching must remain proposal-only and never silently authorize polling or training. |
| Feature snapshots and pre-match features | `features/pre_match.py`, `data/feature_snapshot.py`, feature dataset tests | **Retain; audit point-in-time lineage** | Preserve only information demonstrably available by the forecast cutoff. Require feature-level source and observed-at provenance before broadening model use. |
| Chronological validation and metrics | `validation/splits.py`, `walk_forward.py`, `metrics.py` and tests | **Retain; make common gate** | Time-ordered splits and explicit metrics are foundational. Each market must use target-specific scoring and a final untouched period. |
| Poisson and Dixon–Coles | `models/poisson.py`, `dixon_coles.py`, expected-goals and multimarket modules | **Retain as research baselines; refactor fit/evaluation boundaries** | Simple interpretable baselines are the correct comparison point. The code's existence is not proof of training, calibration, or production readiness. |
| Market contracts/catalogue/settlement | `markets/contracts.py`, catalogue, target and settlement modules; market tests | **Retain; require per-market acceptance evidence** | Markets have different targets and settlement rules. Do not infer readiness from derivable score labels or shared model output. |
| Strategy/champion/shadow/promotion | `strategy/` modules and extensive tests | **Retain selectively; audit governance duplication** | Shadow evidence, promotion and health controls are useful. Reconcile overlapping registries, ledgers and release gates before adding parallel lifecycle systems. |
| App prototype | `app-prototype/index.html`, CSS and one integration test | **Retain as prototype/reference; refactor after API contracts stabilize** | This is not evidence of a complete production application or admin console. Keep UI claims aligned with implemented APIs. |
| Legacy v1 match contract | `data/ingest.py` and the v2 bridge in `schema_v2.py` | **Compatibility refactor; eventual retirement only after usage audit** | The v2 bridge deliberately preserves backward compatibility. Do not remove v1 until imports, CLI use, callers and tests prove migration is complete. |
| Duplicate/overlapping infrastructure | Multiple result, observation, fixture, polling, activation and evidence stores visible in source and PR queue | **Audit before extension; consolidate where semantics overlap** | More ledgers do not automatically improve integrity. Each store needs one authoritative event definition, ownership, migration plan and invariant tests. |
| Unverified model complexity | No evidence in this audit that advanced candidate families passed untouched chronological evaluation | **Do not promote; defer** | Add XGBoost/LightGBM/CatBoost, neural, tactical, HMM, transformer, digital-twin or quantum work only after data readiness and measurable baseline improvement. |
| Retirements | No module was proven safe to delete from tree inspection alone | **No immediate deletion** | Retirement requires caller/dependency analysis, migration evidence and removal tests. |

## Critical evidence gaps

1. The current MODEL-12 WFD audit documentation reports 114,465 canonical records, but all have date-only precision and the canonical schema lacks a separately evidenced result-publication/availability timestamp. The strict chronological eligible count is therefore zero. This is a data limitation, not a modelling problem.
2. `retrieved_at_utc` records collector retrieval, not first public result availability. It must not be substituted for publication time.
3. The market-readiness matrix says full-time goals, BTTS, 1X2 and double chance target derivation exists, while historical model datasets remain unverified. Team goals and period/statistics markets have additional contract and data gaps.
4. README status text is older and conflicts with later detailed docs: it says no historical dataset has been imported or independently verified, while MODEL-12 documentation describes a pinned acquisition artifact and audit observations. Update the README only after reconciling the exact current artifact and its licence/provenance status; do not resolve this by guessing.
5. The project metadata declares no runtime dependencies, labels the package proprietary, and has no repository licence field. This audit makes no new licensing determination.

## CI and change-control observations

- The normal Python CI installs the package with dev extras and runs the full `pytest` suite.
- The dedicated WFD workflow downloads a pinned acquisition artifact and is conditionally scoped to a specific feature branch. Its skipped result on unrelated PRs is expected under the current condition, but it means those PRs do not independently re-run the WFD acquisition audit.
- The open PR queue is highly fragmented. At least 100 open PRs were returned in the first page, many draft and overlapping in MODEL-12 and data lifecycle areas. Before opening more work in those areas, inspect existing diffs and dependencies; prioritize resolving failing exact-head CI and integrating coherent dependency chains rather than creating another parallel implementation.
- PR #765 is architecture-only and draft. Its CI passed at the inspected head; it is not implementation or release evidence.

## Prioritized next engineering actions

1. Resolve failing exact-head CI in the highest-dependency MODEL-12 polling PR chain. Obtain the pytest traceback, fix the root cause on the existing feature branch/PR, and rerun CI. Do not infer the cause from the failure status alone.
2. Map dependencies and overlap among PRs #732, #736, #754, #756–#764 before integrating; identify one authoritative prospective polling path and close or supersede duplicate paths only with verified evidence.
3. Complete the component-level audit with import/caller/dependency analysis before any legacy deletion or large-scale refactor.
4. Reconcile README and status ledger against pinned artifacts, current CI and the exact training-eligibility report.
5. Keep training blocked until a lawful source provides auditable kickoff chronology, result-availability evidence, stable identities, expected fixture coverage and sufficient samples for chronological evaluation.

## Limits of this audit

No repository checkout or local Python environment was available in this run. No local tests were executed, no data was imported, no model was fitted, no credentials were used, and no production service was changed. GitHub Actions statuses above are reported as observed; a successful architecture-PR CI run does not validate the engine's models or data.
