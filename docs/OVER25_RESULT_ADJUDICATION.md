# Independent result adjudication and shadow settlement

## Workflow

1. Preserve each result claim as an immutable `EvidenceRecord` in the
   hash-chained evidence ledger. Each record must identify its publisher,
   authority class, HTTPS URL, observation time and (when known) score.
2. An identified reviewer records an append-only adjudication decision.
   The existing evidence ledger requires two distinct publishers and at least
   one `primary_official` source before a `confirmed_score` can be written.
3. The settlement bridge verifies the complete evidence-ledger hash chain,
   reads the latest decision for the fixture discrepancy, rechecks the cited
   evidence and only then calculates the Over 2.5 binary outcome.
4. A later `unresolved` or `rejected_claim` decision prevents settlement,
   even if an earlier confirmation exists.

## Boundaries

- This bridge does not discover or fetch results and does not independently
  certify that a publisher was correctly classified as official. Reviewer
  identity and authority classification remain governance inputs.
- The shadow forecast must already exist and the shadow ledger enforces
  settlement after kickoff and one settlement per forecast.
- Settlement records retain the primary official evidence URL/publisher;
  the operational journal retains the decision ID, reviewer, cited evidence
  IDs, confirmed score and hash of the decision event.
- Hash chaining is tamper-evident only relative to the retained ledger; it is
  not a digital signature or WORM guarantee.
- No model promotion, production deployment, provider activation or wagering.
