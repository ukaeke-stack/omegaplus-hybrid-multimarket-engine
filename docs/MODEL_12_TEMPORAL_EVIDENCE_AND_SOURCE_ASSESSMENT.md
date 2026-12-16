# MODEL-12 temporal evidence contract

## Provider capability assessment (16 December 2026)

The current WFD v1.0.0 snapshot is not suitable for historical point-in-time
validation. It supplies date-only match dates, no kickoff timestamp, and no
row-level result-publication timestamp. Its file retrieval time is not the
historical publication time of each result.

Public provider documentation reviewed for this assessment:

| Candidate | Evidence documented | Missing for strict historical backtest | Assessment |
|---|---|---|---|
| Sportmonks Football API v3 | Fixture starting datetime/Unix timestamp; fixture state; `last_processed_at`; historical fixtures via add-on | `last_processed_at` is an update-processing field, not documented as the first public availability time of each result; no explicit result-publication timestamp found in reviewed fixture description | Potential licensed kickoff/fixture source; publication-time evidence unproven |
| football-data.org API | Match `utcDate`, status, competition and season identifiers | Reviewed match resource does not document when a completed score first became public | Potential fixture/result cross-check; publication-time evidence unproven |
| OpenLigaDB | Match datetime, league/group and team identifiers; community-entered results | User-maintained data, no editorial review or guarantee of completeness/timeliness; no per-result publication timestamp documented | Not acceptable as sole benchmark source |
| Football Fixtures API (footballapi.org) | Historical fixture fields include `kickoff_utc`, stable match/team IDs, scores, rescheduling flag and coverage | Reviewed documentation does not establish per-result publication timestamp or immutable historical snapshots; commercial/redistribution rights require separate confirmation | Strong kickoff/identity candidate; publication-time and rights gates unresolved |
| Football Soccer API | Advertises historical match archive and match IDs | Public documentation reviewed does not establish first-publication timestamps or independently archived point-in-time snapshots; rights terms need full review | Do not rely on marketing coverage claims for benchmark eligibility |

This is a documentation-level capability screen, not a vendor certification,
API test, purchase, legal opinion, or confirmation of actual account coverage.
No provider has yet passed every gate. A provider can supply kickoff timestamps
without supplying historical knowledge-time evidence.

## Temporal evidence rules

1. Keep match kickoff and result availability as separate UTC-aware facts.
2. Preserve provider publication timestamps only with a named publisher and
   independently resolvable HTTPS evidence reference.
3. Preserve our own first-observed timestamp, collector identity and immutable
   observation reference. This is a conservative availability bound for
   prospective collection.
4. The effective result-availability time must never be earlier than our first
   observation. A provider publication time earlier than first observation is
   retained as provenance, but first observation remains the conservative
   bound for this system's point-in-time knowledge.
5. A bulk archive retrieved in 2026 cannot be used to claim the records were
   available to the engine in 2024. Its records become available to this
   pipeline no earlier than the archive's actual first-observed time.
6. Missing publication/observation evidence is not imputed from match date,
   season, round, midnight normalization, or a generic file retrieval time.
7. Historical chronological backtests must use archived snapshots or
   independently evidenced source publication events whose availability time
   is no later than the simulated forecast cutoff.

The `TemporalEvidence` model implements validation for timezone-aware
kickoff, first-observed evidence, optional provider publication evidence,
and conservative cutoff eligibility. It is a data contract only; it does not
retroactively create missing timestamps in WFD.

## Acquisition decision

Do not select a single source as sufficient yet. The next provider due-diligence
step is to obtain written rights/retention terms and a representative sample
from a licensed provider, then test the actual payload for kickoff precision,
stable identities, result publication/first-observed semantics, correction
history, and historical snapshot availability. Keep every source disabled
until these gates are demonstrated.
