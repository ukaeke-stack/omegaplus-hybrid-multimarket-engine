# MODEL-11 development policy: WFD research path

## Owner decision

The strict WFD chronological benchmark is **not a development gate for MODEL-11**.
Development, experimental fitting, inference research, diagnostics, and other
non-production work may proceed without strict WFD benchmark-eligible records.
This exception applies only to MODEL-11 and does not alter the evidence or
validation policies of other models.

The current WFD v1.0.0 snapshot has zero records eligible for the strict
result-availability-based chronological benchmark. That count remains an
accurate description of the strict benchmark dataset; it is no longer a
condition that blocks MODEL-11 research.

## Permitted MODEL-11 work

- Historical unordered fitting on checksum-pinned WFD records with explicit
  row-level training-licence allowlists and preserved dataset attribution.
- Season-grouped experimental effects. Season labels are categorical grouping
  keys only; they do not establish chronology.
- Parameter sensitivity, robustness, ablation, and non-chronological
  diagnostics.
- Experimental expected-goals rates and probability-distribution research.
- Synthetic tests and explicitly labelled non-chronological experiments.

These activities must identify their data, assumptions, sample sizes, exclusions,
and limitations. Unordered fitting and in-sample diagnostics must not be
presented as chronological validation or independent predictive performance.

## Separate claims and controls

Removing the benchmark gate does not create evidence that the WFD release lacks.
In particular, it does not establish historical result-publication timestamps,
prediction-time information sets, chronological validation, predictive accuracy,
future-match performance, calibration, or production readiness.

The strict evidence resolver and rolling-origin benchmark implementation remain
available as optional research infrastructure. They must continue to fail closed
when strict timestamp evidence is absent. Their zero-eligible-record result
must not block the permitted MODEL-11 research activities listed above.

Forecasting authorization, production deployment, promotion, and real-world
performance claims remain separate decisions and are not granted by this policy.
No production promotion or merge is authorized by this document.

## CI policy

CI must validate MODEL-11 code, tests, data-contract checks, and reproducibility
where configured. CI must not require a positive strict WFD benchmark-eligibility
count for MODEL-11 research changes. A strict chronological benchmark may run
only when its own evidence and fold requirements are met; absence of eligible
WFD rows is not a CI failure for the unordered research path.

## Scope

This exception applies only to MODEL-11 in
`ukaeke-stack/omegaplus-hybrid-multimarket-engine`. It does not waive data
licensing, provenance, integrity, ordinary engineering tests, or any other
model's validation requirements.
