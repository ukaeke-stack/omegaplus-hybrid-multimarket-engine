# Import CLI

Install the package, create a source registry entry after reviewing its terms, and set that entry's `enabled` field to true only when the source is approved for the intended use.

Run:

```bash
omegaplus-import --source-id YOUR_SOURCE_ID --input data/matches.csv --registry config/data_sources.json --output artifacts/import-001
```

The input must already use the canonical CSV header and UTC-aware ISO-8601 timestamps. Every row's `source` value must exactly match the registry source ID. The command exits with status 2 and writes an error to stderr if validation or import fails. Successful imports produce a SHA-256 provenance manifest and JSON/Markdown quality reports. The importer does not download data or enable a source automatically.
