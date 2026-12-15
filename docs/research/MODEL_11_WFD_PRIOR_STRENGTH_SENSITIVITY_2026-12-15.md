# MODEL-11 WFD prior-strength sensitivity study

Date: 2026-12-15

## Purpose

Assess how the categorical season-effect stability diagnostics change when the
season-to-pooled shrinkage prior strength changes. This is a parameter
sensitivity experiment on an unordered historical snapshot. It is not model
selection by predictive performance.

## Reproduction provenance

The committed CLI completed successfully in GitHub Actions:

- Workflow run: 49598227033
- Head commit: 95ec9038f87ad118441387ec81c4c409801ab06a
- Pinned source archive SHA-256:
  `cdaa881c3e5816bc729d7e0f2050644899f4092f007099f55aa418ec11eaddb8`
- Pinned canonical snapshot SHA-256:
  `d513eca971ddf7bd48ebd9a4f3a48de5a5dd3e833bd4123cc30da4ed2ece2c3a`
- CLI report artifact SHA-256:
  `197f5b4a8bb093dfa1830e63c95a7cbfccf3e094150907885f269696e4199492`

All five CLI reports covered the same 114,465 canonical rows, 42 pooled
competition fits, and 335 season groups. All 335 groups were fitted, with no
pooled-fallback groups.

## Aggregate sensitivity

| Prior strength (rows) | Median attack rank correlation | Median defence rank correlation | Median shrinkage weight |
|---:|---:|---:|---:|
| 10 | 0.784 | 0.803 | 0.974 |
| 20 | 0.788 | 0.811 | 0.950 |
| 40 | 0.803 | 0.820 | 0.905 |
| 80 | 0.818 | 0.832 | 0.826 |
| 160 | 0.838 | 0.858 | 0.704 |

The 10th-percentile attack correlation ranges from 0.550 to 0.622 across this
grid; the defence equivalent ranges from 0.535 to 0.587. The weakest attack
correlation rises from 0.313 at prior 10 to 0.382 at prior 160. The weakest
defence correlation rises from 0.272 to 0.350.

These increases are expected in direction: stronger shrinkage pulls seasonal
effects toward the pooled estimates, so agreement with pooled rankings rises.
That is not evidence that prior 160 is more predictive or intrinsically better.
The current experiment cannot select an optimal prior.

## Persistent instability clusters

The lowest attack correlations across all five priors consistently include
Football League First Division seasons:

- 1981–82: mean correlation 0.338 across priors
- 1938–39: 0.374
- 1966–67: 0.395
- 1973–74: 0.410
- 1975–76: 0.411

The lowest defence correlations consistently include:

- 1936–37: mean correlation 0.302
- 1959–60: 0.309
- 1963–64: 0.331
- 1923–24: 0.333
- 1958–59: 0.340

Each of these full-season groups has 462 match rows and 22 distinct teams in
the canonical snapshot. The instability therefore cannot be dismissed simply
as a low-row-count fallback problem. The current output does not establish
whether it reflects genuine season-to-season team changes, pooled-baseline
composition, team identity/mapping issues, historical data quality, or model
misspecification.

## Interpretation and next work

1. Do not change the default prior from 40 based only on this analysis.
2. Inspect team-level attack and defence effect deltas and rank movements for
   the persistent low-correlation seasons; validate team-name identity and
   season membership before attributing changes to football dynamics.
3. Add a second independent diagnostic: within-season resampling or
   split-sample parameter stability. This must remain descriptive and
   unordered unless a separately justified chronology becomes available.
4. Only evaluate forecasting performance after a valid prospective or
   chronological evidence source is available. Do not treat correlation with
   pooled parameters as a forecasting score.

## Scientific status

- Strict WFD chronological benchmark eligible records: 0.
- Result-publication timestamps established: no.
- Chronological validation performed: no.
- Predictive accuracy established: no.
- Forecasting or production authorization: no.

The zero-record strict benchmark remains excluded as a MODEL-11 research
development gate, but all chronological and production claims remain
unauthorized.


## Corrected active-team stability analysis

The original rank correlations compared all pooled teams, including teams absent
from a given season whose seasonal effects simply retained pooled values. That
comparison overstated the agreement relevant to the season's actual participants.
The v3 report now also compares only teams appearing in that season's match rows
and shared by both effect maps.

The corrected active-team results across all 335 fitted season groups are:

| Prior strength | Attack median | Attack p10 | Attack minimum | Defence median | Defence p10 | Defence minimum |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 0.529 | 0.170 | -0.195 | 0.561 | 0.073 | -0.331 |
| 20 | 0.542 | 0.179 | -0.195 | 0.561 | 0.080 | -0.331 |
| 40 | 0.553 | 0.195 | -0.182 | 0.574 | 0.104 | -0.292 |
| 80 | 0.574 | 0.217 | -0.151 | 0.586 | 0.133 | -0.266 |
| 160 | 0.604 | 0.260 | -0.120 | 0.621 | 0.182 | -0.243 |

All 335 groups produced both active-team correlations. The negative minima
show that some season-specific team orderings are materially different from
the pooled ordering, even after shrinkage. As prior strength rises, active-team
agreement also rises; this remains a consequence of shrinkage toward the pooled
reference, not an independent measure of predictive quality.

### Targeted source-structure audit

The pinned canonical CSV was independently inspected for three low-stability
seasons:

| Competition / season | Match rows | Teams | Home appearances per team | Away appearances per team |
|---|---:|---:|---:|---:|
| Football League Second Division 1987–88 | 506 | 23 | 22 | 22 |
| Football League First Division 1949–50 | 462 | 22 | 21 | 21 |
| Football League First Division 1923–24 | 462 | 22 | 21 | 21 |

Each sampled season has balanced home/away appearances for every team, and
the inspected team labels contained no exact case/punctuation-only duplicates
under a conservative normalized-label check. This weakens the narrow
hypotheses of incomplete round-robin coverage or trivial label duplication
for these three samples. It does not rule out historical identity changes,
incorrect cross-season entity linkage, source score errors, or other mapping
problems. The audit is deliberately limited to these three samples.

### Interpretation update

The active-team metric materially changes the interpretation: pooled-to-season
rank agreement is moderate at the median and can be negative in individual
seasons. Do not characterize the earlier all-team correlations as the
stability of the active season participants. The next useful diagnostic is
within-season split-sample stability (for example, independent fixture subsets
with balanced home/away representation), alongside a broader team-identity
audit. Any split-sample comparison remains unordered and descriptive.

The prior-strength default remains 40. Neither the active-team correlations nor
the limited schedule audit provides a principled predictive criterion for
choosing another value.
