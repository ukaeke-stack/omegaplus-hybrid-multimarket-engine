# Verified Over 2.5 shadow forecast executor

This operator-invoked executor is the first bridge from a durable fixture claim
to a prospective Over 2.5 shadow forecast. It does not run a scheduler, contact
a provider, or execute wagers.

## Execution checks

1. Resolve the claim from the durable fixture-run ledger and verify its stored
   fixture, competition, source, kickoff and fixture fingerprint.
2. Recheck that the fixture remains scheduled/not-started, its timestamped
   kickoff is still in the future with the configured minimum lead, and its
   feed timestamp is within the configured freshness limit.
3. Require the fixture source to be registered and acquisition-enabled.
4. Load the model using `verify_research_model_artifact`; independently
   recompute its SHA-256 and require the research-only lifecycle flags.
5. Reconstruct only the persisted time-decayed Poisson/Dixon-Coles model
   families. Other model families fail closed rather than receiving a guessed
   probability.
6. Load and verify the persistent dataset snapshot. Match its digest, record
   count, schema, creation timestamp, source IDs and approval references to
   model training provenance. Recheck model-training permission for every
   training source in the supplied source registry.
7. Require a fresh, non-future fit cutoff and compute the actual Over 2.5
   probability through the existing goal-distribution implementation.
8. Record the forecast in the append-only shadow ledger and operational journal.

No caller-supplied integrity booleans are accepted. The executor derives
verification from the actual persisted artifacts.

## Limits and operational cautions

- This is research shadow execution only. Artifacts remain
  `research_only`, not promotion-eligible and not deployment-authorized.
- The executor is operator-invoked; there is no cron, daemon, background queue,
  live fixture polling or provider request.
- The fixture source must currently be acquisition-enabled. Every dataset
  source must currently be enabled and model-training-approved. Approval
  references are compared to the persisted manifest, but this code cannot
  independently certify the legal meaning or continued validity of contracts.
- The model artifact loader currently supports persisted time-decayed
  Poisson/Dixon-Coles models only. Expected-goals artifacts are rejected.
- The claim ledger now stores an append-only execution intent before the
  forecast write and a completion receipt after it. If a process stops after
  the forecast is persisted but before the receipt, a retry verifies the
  existing forecast against the same intent and completes the receipt rather
  than inserting a duplicate.
- The claim/receipt store and forecast store remain separate SQLite databases;
  this is a recoverable intent/receipt protocol, not a cross-database atomic
  transaction. If either store is unavailable, execution remains incomplete
  until a retry reconciles the persisted state.
- SHA-256 and SQLite triggers are tamper-evident/append-only controls, not
  signed WORM storage or distributed locking.
- Tests are added in this PR; they are not represented as passing until CI or
  a local test run is observed.
- No production model deployment, provider activation, autonomous result
  adjudication, autonomous betting or wagering is implemented.
