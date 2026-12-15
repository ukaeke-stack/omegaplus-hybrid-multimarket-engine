# Football-Data.co.uk CSV adapter

The adapter supports the provider's historical CSV shape: division code, match date, home/away teams, full-time goals and optional result, half-time, match statistics and bookmaker odds columns. It tolerates extra columns and UTF-8 BOMs.

## Explicit controls

- A SHA-256 digest must be supplied independently and must match the exact local CSV.
- Each `Div` code requires a reviewed mapping to competition ID, name, country and season.
- Retrieval timestamp must be timezone-aware.
- The upstream file URL must be HTTPS.
- A licence label must be supplied explicitly; the label is provenance only and does not grant rights.
- `Time` is retained as source-local text. It is not converted to UTC because the file does not establish an IANA timezone.
- Canonical v2 contains settled full-time scores. Odds, half-time scores, source-local time and selected match statistics are retained in a separate source-native sidecar record through `odds_sidecar_records()`.

## Usage

Construct `FootballDataCoUkCsvAdapter` with the local file, independently obtained checksum, reviewed division map and provenance. Pass `football_data_co_uk_adapter(adapter)` to `ingest_registered_source`. The registered source must be explicitly enabled for the selected purpose. No source permissions are enabled by this adapter.

The parser rejects malformed dates/scores, unsupported divisions, contradictory FTR values, invalid odds and checksum mismatch. It does not download data, resolve team aliases, infer competition mappings or certify the provider's terms for model training or commercial use.

Reference CSV field descriptions: https://www.football-data.co.uk/notes.txt
