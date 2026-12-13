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
the distinct fixtures represented in the ledger.

This is a coverage diagnostic, not a timestamp-authenticity check. It does not
prove that an archive observation is genuine, that a timestamp is correct, or
that the score-version snapshot is complete. Run the separate result-version
bundle audit before strict evaluation. Missing availability evidence remains
missing; the report never substitutes retrieval time or kickoff time.
