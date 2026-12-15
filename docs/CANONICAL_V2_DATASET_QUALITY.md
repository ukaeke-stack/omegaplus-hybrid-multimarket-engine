# Canonical v2 dataset quality and coverage audit

`audit_v2_dataset()` profiles canonical v2 rows before any model-training
eligibility decision. It reports:

- row and unique-ID counts, including duplicate ID count;
- potential same-day fixture duplicate groups and conflicting-score groups;
- competition, country, competition-season, team, upstream-licence and date
  precision counts;
- date-only versus timestamped row counts and date coverage;
- settled Over 2.5 target frequency for the supplied sample.

The audit does not remove repeated rows, choose between conflicting scores,
or claim that observed coverage is complete. Same-day fixture grouping is a
candidate detector, not proof of duplication: legitimate same-day doubleheaders
can be flagged. Review those groups using independent fixture identifiers and
source records.

A count of zero for a competition or season is not meaningful unless there is
an independently sourced expected-fixture inventory. Absence from a dataset
cannot distinguish an unscheduled match from a missing record. Keep coverage
claims bounded to the supplied dataset and report expected-versus-observed
coverage only when a separate authoritative fixture inventory exists.

Run this audit before applying the v2 training eligibility gate. Quality
profiling and rights/kickoff eligibility are separate controls; neither
establishes that a score is factually correct or that a licence permits use.
