# Safety alert evaluation

`SafetyAlertEvaluator` evaluates one point-in-time view of the durable safety
outbox, persisted worker heartbeats, and (when supplied) the independent
incident journal.

It emits structured alert candidates for:

- No heartbeat history / worker monitoring not configured.
- Workers last reported as degraded or stopped.
- Stale worker heartbeats.
- Dead-letter safety operations.
- Expired operation leases.
- Oldest unresolved queue item exceeding its configured age.
- Unresolved safety incidents in the independent journal.

Example:

```python
from datetime import datetime, timezone

from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.safety_operations import SafetyOperationOutbox
from omegaplus_engine.strategy.safety_alerts import SafetyAlertEvaluator

registry = MarketEligibilityRegistry("/var/lib/omegaplus/eligibility.sqlite")
outbox = SafetyOperationOutbox(registry)
report = SafetyAlertEvaluator().evaluate(
    now=datetime.now(timezone.utc),
    outbox=outbox,
)
print(report)
registry.close()
```

## Operational boundaries

- This is evaluation only. It does not send email, SMS, webhook, PagerDuty,
  Slack, or other notifications.
- Alert IDs are stable for a condition and subject, so an external delivery
  adapter can deduplicate repeated observations. A delivery adapter must
  persist its own delivery attempts and acknowledgements.
- The result is a point-in-time snapshot, not a liveness guarantee.
- A missing heartbeat means monitoring is unconfigured, not that a worker is
  confirmed stopped.
- A worker heartbeat cannot prove process liveness between persisted records.
- Supply the incident journal to include incidents that could not be written
  to the primary eligibility store. If it is omitted, incident monitoring is
  explicitly reported as not configured.
- Alert thresholds are configurable. Defaults are conservative operational
  triggers, not service-level objectives.
- The evaluator does not mutate eligibility state, queue state, heartbeat
  history, or incident history.
