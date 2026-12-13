# Configured historical coverage thresholds

Observed season counts alone do not establish whether a dataset is adequate.
The optional `CoverageExpectation` contract lets maintainers set a minimum
match-row threshold for a named competition and season. The evaluator reports
`meets_minimum` or `below_minimum`; an absent season is treated as zero rows.

Thresholds are explicit configuration decisions, not inferred from observed
data. A passing threshold is **not** a completeness certificate: it does not
prove that every scheduled fixture, date range, round, or provider record is
present. Before training, independently compare the imported dataset with
provider coverage metadata or an authoritative fixture inventory, inspect
missing dates/rounds, and reconcile cross-source discrepancies.

No default thresholds are supplied because expected season sizes vary by
competition, format, and season. Do not use arbitrary universal counts to
approve training data.
