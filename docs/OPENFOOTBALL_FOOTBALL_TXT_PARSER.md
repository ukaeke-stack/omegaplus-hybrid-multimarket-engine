# OpenFootball Football.TXT Parser

The parser in `omegaplus_engine.data.football_txt` reads settled result rows
from OpenFootball's Football.TXT files. It extracts the competition header,
date rows, teams, full-time scores and optional half-time scores.

## Deliberate timestamp boundary

Football.TXT files may provide a local kickoff time without an explicit IANA
timezone, and some results contain only a calendar date. The parser therefore
stores `kickoff_local` as a wall-clock string and records its precision and
unknown timezone status. It does **not** convert that value to UTC, guess a
timezone from a country, or synthesize a kickoff time. A separately reviewed
competition/venue timezone mapping is required before creating canonical
UTC `MatchRecord` values.

## Result handling

- Settled full-time score rows are parsed.
- Half-time scores are retained when present.
- Scoreless fixtures and rows marked postponed or abandoned are not treated as
  completed results.
- Source path, line number, source ID and deterministic row hash are retained.
- Team names are preserved exactly; alias resolution is a later reviewed step.

The parser is not an importer for Football-Data.co.uk or Open-matchday. Those
sources require independent format, provenance and rights review.
