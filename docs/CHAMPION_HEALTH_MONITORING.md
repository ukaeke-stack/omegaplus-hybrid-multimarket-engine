# Champion health monitoring and rollback trigger

`ChampionHealthMonitor` accepts settled, paired performance windows comparing the active champion with its previous champion snapshot. It requires the evidence to identify the current candidate, prior benchmark, market, time window, sample size, confidence-bound degradation estimates, calibration errors, and a SHA-256 evidence fingerprint.

A window is considered materially degraded when either:
- Both the lower confidence bounds for Brier and log-loss degradation exceed their configured tolerances; or
- Both expected and maximum calibration errors exceed their configured limits.

Insufficient sample windows do not count as degradation. A rollback is triggered only after the configured number of consecutive degraded windows. A healthy or underpowered window resets the streak. The rollback call is guarded by the existing bounded authorization, market allowlist, authorization expiry, and expected-current-candidate check.

Window evidence is stored append-only. Replaying an identical window is idempotent, including after rollback. Conflicting reuse of a window ID is rejected.

This is a rollback decision engine, not a live monitoring service. It does not fetch results, settle matches, calculate confidence intervals, schedule windows, or deploy the restored champion into a serving runtime. Those inputs and integrations remain separate requirements. Its confidence bounds and calibration summaries must come from an independently verified evaluator, not caller-supplied guesses.
