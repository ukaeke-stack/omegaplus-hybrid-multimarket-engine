# Historical match quality audit

`omegaplus_engine.data.match_quality.build_match_quality_report` produces a
read-only quality report for canonical `MatchRecord` collections.

It reports record counts, kickoff coverage, competition/source coverage,
exact-identity duplicate candidates, repeated source records, canonical ID
conflicts, and score disagreements. Duplicate candidates are not merged.
Conflicting scores are not resolved automatically.

The current candidate identity is exact UTC kickoff + competition label +
ordered home/away team labels. Team aliases, competition aliases, neutral-site
identity, and corrected kickoff times require an explicit mapping/reconciliation
stage before they can be compared safely.

A clean report is not evidence that a dataset is complete, that a provider is
authentic, or that a match result is correct. Preserve original provider exports
and investigate every conflict before producing evaluation datasets.
