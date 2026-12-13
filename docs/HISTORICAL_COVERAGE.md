# Historical coverage summaries

The engine can summarize the records it has actually imported by competition
and season using `summarize_season_coverage(records, season_start_month=7)`.

The default season boundary is July, producing labels such as `2025-26`.
Set a different start month for competitions with a different season calendar.
The output includes observed row counts, per-source counts, and first/last
kickoff timestamps.

**Important:** these are observed-data coverage summaries, not completeness
certificates. A season with 30 imported matches is not necessarily complete;
expected fixture counts or provider coverage metadata must be compared
separately before treating it as suitable for model training. No missing
matches are fabricated or imputed.
