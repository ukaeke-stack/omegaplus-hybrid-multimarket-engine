# Coverage registry audit CLI

Run from the repository root:

```bash
omegaplus-audit-coverage \
  --inventory config/competition_inventory.global.json \
  --coverage config/source_competition_coverage.example.json \
  --sources config/data_sources.example.json \
  --output reports/coverage-registry-audit.json
```

The command validates source IDs, competition IDs and bidirectional mapping
consistency, then emits inventory and source-coverage counts.

A successful audit means only that declarations are internally consistent.
It does not verify provider contents, season completeness, match accuracy,
licensing, or commercial/training eligibility. It does not enable any source.
