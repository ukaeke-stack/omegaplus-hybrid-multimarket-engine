# Multi-market data readiness

Last reviewed: 2026-12-19

This matrix records what is evidenced in the repository today. "Derivable from scores" describes the target-label logic, not the existence of a licensed, sufficiently large historical dataset. No market becomes production-ready from this document or from unit tests.

## Readiness matrix

| Market family | Outcome evidence required | Current repository evidence | Research status | Blocking evidence |
|---|---|---|---|---|
| Full-time total goals, Over/Under half-goal lines | Verified full-time home/away goals; exact line and settlement contract | Canonical completed-score ingestion exists; score-target adapter added in PR #681 | Target derivation implemented; historical model dataset not verified | Credentialed import, source/licence audit, timestamp and competition coverage, sample sufficiency, walk-forward evaluation |
| BTTS Yes/No | Verified full-time home/away goals | Same completed-score source fields; target derivation added in PR #681 | Target derivation implemented; historical model dataset not verified | Same data lineage and evaluation gates as total goals |
| Match result 1X2 | Verified full-time home/away goals | Same completed-score source fields; target derivation added in PR #681 | Target derivation implemented; historical model dataset not verified | Same data lineage and evaluation gates as total goals |
| Double chance | Verified full-time home/away goals | Same completed-score source fields; target derivation added in PR #681 | Target derivation implemented; historical model dataset not verified | Same data lineage and evaluation gates as total goals |
| Team goals | Verified full-time home/away goals and exact side/line contract | Score fields exist; dedicated team-goal target adapter not yet added | Planned | Target contract, data lineage and independent validation |
| Half-time result / half-time goals | Verified half-time score and period-specific settlement definition | No verified half-time score ingestion/coverage established in current evidence | Blocked / unverified | Provider endpoint and historical coverage verification, settlement semantics, target adapter |
| Total shots / shots on target | Per-match event statistics with provider-specific definitions, corrections and timestamps; exact offer line | Market families exist as dormant discovery candidates; no verified historical stats feed or training dataset | Discovery-only / blocked | Authorized source, historical depth, shot/SOT definitions, corrections, competition coverage, exact settlement rules |
| Team shots / team shots on target | Per-team event statistics, side mapping and exact offer contract | Dormant discovery families only | Discovery-only / blocked | Same as shots, plus team attribution and side consistency |
| Corners | Verified corner statistics and exact period/settlement contract | Catalogue entry only; no verified imported dataset | Planned / blocked | Authorized historical provider, correction policy, period semantics, coverage and evaluation |
| Cards | Verified card events/statistics, card inclusion rules and exact settlement contract | Catalogue entry only; no verified imported dataset | Planned / blocked | Authorized historical provider, red/yellow inclusion rules, corrections, coverage and evaluation |
| Bookmaker offer prices and numeric lines | Time-stamped provider offers tied to fixture, market contract, line, selection and settlement rules | Generic provider-offer discovery contract exists; no verified bookmaker feed/history import recorded | Contract infrastructure only | Provider authorization, historical line/price depth, timestamp fidelity, event/market identity reconciliation |
| Correct score / handicap | Verified score outcomes plus exact market-specific settlement semantics | Catalogue entry only | Planned | Contract-specific settlement, provider offers, adequate data and independent evaluation |

## Source and licensing rules

- API-Football fixture and completed-result adapters are present in the repository. A credentialed live connection and historical import have not yet been verified.
- Do not infer that completed fixture scores imply historical shots, shots on target, corners, cards, half-time scores, or bookmaker offer history.
- Each provider endpoint, plan entitlement, terms/licence, field definition, competition coverage, timestamp semantics and correction policy must be checked separately before ingestion or model training.
- An endpoint returning a statistic for some fixtures does not establish complete or representative historical coverage.
- Provider offers and match statistics are different data products. A statistics feed cannot reconstruct historical bookmaker lines or prices.
- Unlicensed, undocumented, stale, incomplete or semantically conflicting records remain quarantined.

## Shared features and target isolation

- Shared pre-match features may include only information available at the prediction cutoff.
- Market-specific outcome labels are derived separately from verified post-match records and must never be included in feature snapshots.
- Score-derived labels currently supported in PR #681 are restricted to full-time regulation time (90 minutes plus stoppage, excluding extra time and penalties): total-goals Over/Under half-goal lines, BTTS, match result and double chance.
- Quarter-goal Asian lines, pushes, half-wins, extra-time markets and non-score markets are intentionally rejected until their own settlement adapters exist.
- Shots, corners and cards require their own event-level target derivation; goals or possession must never be used as substitute labels.

## Promotion gates

A market can move from discovery to research only after provider authorization, target/settlement semantics, source provenance and sufficient usable data are established. It can move from research to shadow evaluation only after leakage-safe chronological splits, independent baselines, sample sufficiency and calibration checks pass. Production promotion additionally requires prospective evidence, calibrated uncertainty, monitoring, rollback and an auditable model/data/contract release record.

No market is automatically activated by catalogue presence, target code, passing unit tests, or the availability of a fixture endpoint.
