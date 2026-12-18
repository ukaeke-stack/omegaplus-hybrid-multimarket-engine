# Independent fixture and result reconciliation

## Matching strategy

Provider-specific match IDs are not comparable across providers. This first implementation groups records using normalized competition ID, UTC match date, home team and away team. It does not use fuzzy matching or silently infer team aliases. Alias mapping and rescheduled-fixture identity require separately reviewed evidence.

## Detected discrepancies

- Fixture present in the reference source but missing from another source.
- Fixture present in another source but absent from the selected reference.
- Duplicate normalized fixture keys within a provider.
- Conflicting full-time scores.
- Kickoff timestamp spread greater than the configured tolerance (default five minutes).
- Date-only rows whose kickoff cannot be compared.

A clean report means no discrepancies were detected under this exact-key method; it does not prove that the reference source is authoritative or that all fixtures were scheduled correctly.

## Reference source selection

The caller must explicitly choose the reference source. Do not automatically assume a commercial provider is authoritative. For NPFL, use official league/federation/club evidence when available and preserve its source URL and licence metadata.

## Limitations and next steps

- Exact normalized keys do not reconcile home/away reversals, spelling variants beyond punctuation/diacritics, aliases, reschedules, neutral venues or competition-ID changes.
- A date-only record is not assigned a fabricated kickoff.
- Score conflicts are surfaced; this module never chooses a winning score.
- Extend with reviewed team/competition aliases, reschedule linkage, official fixture schedule imports and adjudication records.
- Require independent evidence before resolving discrepancies and preserve the audit trail.
