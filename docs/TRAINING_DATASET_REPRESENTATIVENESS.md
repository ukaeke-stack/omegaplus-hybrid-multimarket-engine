# Dataset representativeness and sampling-bias audit (TRAINING-06)

TRAINING-06 adds a read-only audit of declared competition-season coverage,
calendar-month presence, competition concentration, distinct team coverage,
feature-source concentration, and per-market outcome distributions across
train, validation, and test.

The dataset must declare expected competition-season match counts and
calendar months. These expectations are supplied by upstream curation; this
module does not independently establish fixture completeness or the truth of
the declared counts. Thresholds are caller-controlled and are reported with
the audit result.

## TRAINING-23 — Coverage expectation integrity

The minimum-coverage evaluator now rejects malformed expectation identifiers,
boolean/fractional/non-positive thresholds, invalid observed record types,
negative or non-integer observed counts, and duplicate observed
competition-season strata. Duplicate observations are rejected instead of
being silently overwritten by whichever record appears last.

The evaluator continues to report only whether supplied counts meet
maintainer-declared minimums. It does not infer missing fixture counts,
independently validate upstream expectations, or upgrade a count threshold
into proof of season completeness.

The representativeness report flags missing periods, underrepresented
competition-seasons, concentrated competition/source sampling, low team
diversity, and binary market label imbalance. It does not automatically
rebalance, synthesize, remove, or modify records. A pass is not proof that the
dataset represents future fixtures or all football populations, and does not
authorize training, evaluation, forecasting, or deployment.


## TRAINING-24 — Historical evidence and provider independence

A read-only historical evidence audit now groups observations by match ID,
detects score disagreement, and distinguishes evidence verification from
provider independence. A match is labelled corroborated only when every
observation declares verified evidence with a non-empty reference, every
source has a reviewed provider-group mapping, and at least two distinct
provider groups agree on the score.

Repeated observations from one source or multiple source labels mapped to the
same provider group do not count as independent corroboration. Missing
provider-group mappings remain unknown; they are never inferred from source
names. Conflicting scores and unverified evidence receive separate statuses.

The provider-group registry is an explicit upstream review declaration. This
audit does not independently verify corporate ownership, feed lineage, URL
authenticity, or the truth of the result. It does not automatically remove
records, apply source weights, establish legal rights, or authorize training.
Only `over_2_5` remains research-enabled; this work does not activate any
additional prediction market.


## TRAINING-25 — Point-in-time Over 2.5 label eligibility

A separate label-eligibility audit checks whether a historical Over 2.5 result
could have been known by a declared training cutoff. It requires a target
kickoff, result-availability timestamp, label-observation timestamp, verified
evidence state, and evidence reference. Result availability must not precede
kickoff; label observation must not precede result availability; both must be
strictly before the training cutoff.

Rows with missing timestamps, late results, conflicting/unverified evidence,
or missing evidence references are excluded from the eligible label-history
count with explicit reasons. Invalid score types, duplicate match IDs, and
malformed timestamps fail validation. The Over 2.5 label is derived only from
the supplied full-time score (three or more goals).

This audit trusts the supplied availability timestamps and evidence-review
state; it does not independently validate source systems or prove result
truth. It does not modify data or authorize model training. No other market
is enabled or evaluated by this work.
