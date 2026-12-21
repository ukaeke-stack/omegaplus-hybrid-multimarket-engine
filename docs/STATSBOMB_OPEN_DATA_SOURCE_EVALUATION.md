# StatsBomb Open Data source assessment

Official source: https://github.com/hudl/open-data

## Decision
Use StatsBomb Open Data as a supplemental historical source for match outcomes and
event-level research. Do not treat it as a strict chronological training source yet.

The published specification documents match_date, kick_off, scores, match_status and
last_updated on match records. Competition-season metadata contains match_available.

## Timestamp restrictions
- kick_off is a time-of-day without a timezone. The adapter preserves it as a local
  wall-clock value. UTC conversion requires an explicit, independently reviewed IANA
  timezone mapping per competition.
- last_updated is a data-update timestamp, not documented as first public availability
  of the final score.
- match_available is competition-season-level metadata, not per-match publication
  evidence. It is not copied into result_available_at_utc.
- The adapter therefore always leaves result_available_at_utc unset. These rows cannot
  pass the strict result-availability gate without independent per-match evidence.

## Rights restrictions
The repository README describes selected open data for research and requests StatsBomb
attribution for published research/analysis. That wording is not an express commercial
model-training grant. Keep the source pending commercial-use and retention-rights review.

## Acquisition gates
1. Pin the official repository commit SHA and retain raw JSON plus SHA-256 checksums.
2. Inventory available competitions/seasons, male senior coverage, match counts and gaps.
3. Validate timezone mappings before converting kickoff times to UTC.
4. Reconcile each final score with an independently timestamped official or licensed
   source. Never substitute match_available, last_updated or retrieval time.
5. Review commercial rights before training or serving a commercial model.

This integration is an adapter and test suite only. No historical import, licensing
approval, model training or chronological validation is claimed.
