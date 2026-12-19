# Over 2.5 registry integration and prospective shadow ledger

## Experiment registry handoff

`record_over25_gate_in_registry` connects a completed quality-gate report to
the append-only SQLite experiment registry. It requires a pre-registered
Over 2.5 experiment with the exact dataset fingerprint, frozen evaluation
windows, and exactly one pre-registered comparator:
`availability_safe_base_rate`.

The adapter persists the gate report and one immutable fold comparison per
window, then records the lifecycle state as `evaluated`. Failed gates are
also retained as evaluated evidence; they are not discarded or treated as
approval. Approval remains a separate human-attributed registry transition.
The adapter never promotes or deploys a model.

The registry adapter accepts the model artifact digest as explicit input and
checks it against the gate report. The model artifact's cryptographic
verification must still be performed by the caller before this handoff.

## Prospective shadow ledger

`Over25ShadowLedger` records one immutable forecast per fixture, with
probability, model/dataset digests, issue time and kickoff. Forecasts issued
at or after kickoff are rejected. A later settlement must be recorded after
kickoff and includes a publisher label and HTTPS result URL. Settlements
cannot be overwritten.

The summary computes Brier score and log loss over settled forecasts only
and reports pending fixture count. It is descriptive monitoring evidence,
not promotion evidence. This ledger does not fetch fixtures or results,
verify publisher authority, prove that a source was consulted, or run a
background shadow service. An operator must supply and independently verify
the result evidence.

Both ledgers are append-only at the SQL row level. SQLite local-file storage
does not provide a signed audit trail, WORM guarantee, multi-host concurrency
or trusted external timestamping. Back up and access-control the database.
No provider is activated, no live data is acquired, and no wager is placed.
