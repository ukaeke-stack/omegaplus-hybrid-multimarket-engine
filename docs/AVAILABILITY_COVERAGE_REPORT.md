# Result-availability coverage report

Run:

```bash
omegaplus-report-availability-coverage \
  --matches data/canonical-match-v2.csv \
  --availability data/result-availability.csv \
  --output reports/availability-coverage.json
```

The report measures the share of canonical fixtures with at least one
source-backed result-availability ledger entry. It also counts evidence methods.
The denominator is the supplied canonical fixture snapshot; the numerator is
the distinct canonical fixtures represented in the ledger. The JSON also
reports `orphan_fixture_count`: distinct availability-ledger match IDs that
do not exist in the canonical snapshot. Orphans do not inflate coverage or
evidence-method counts, but remain visible for source reconciliation. Method
counts represent valid availability records, not unique fixtures.

This is a coverage diagnostic, not a timestamp-authenticity check. It does not
prove that an archive observation is genuine, that a timestamp is correct, or
that the score-version snapshot is complete. Run the separate result-version
bundle audit before strict evaluation. Missing availability evidence remains
missing; the report never substitutes retrieval time or kickoff time.
