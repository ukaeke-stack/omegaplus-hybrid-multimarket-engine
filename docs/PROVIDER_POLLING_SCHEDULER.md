# Registry-gated provider polling schedule

## Purpose

`enqueue_due_provider_runs` turns fixed polling policies into idempotent work
items in `ProviderIngestionLedger`. It is intended to be called repeatedly by
an external scheduler (cron, a managed job runner, or an application worker).

## Safety and behavior

- Every scheduled source must exist in the source registry.
- Disabled sources are skipped; enabled sources must pass the registry's
  acquisition permission check.
- Each provider schedule declares both its polling interval and minimum
  permitted interval. Configurations faster than the declared minimum are
  rejected.
- A deterministic key identifies the provider and UTC polling window. Repeated
  scheduler invocations in the same window return the same ledger run rather
  than creating duplicate work.
- Naive timestamps, duplicate schedules for one source, and unknown source IDs
  are rejected.
- Model-training and commercial-use approvals remain separate and are not
  granted by scheduling or acquisition enablement.

## Explicit limitations

This is a schedule planner, not a running daemon or provider adapter. An
external scheduler must invoke it, and a worker must claim ledger runs, call
the exact registered/authorized adapter, validate provider response bytes and
canonical records, persist immutable snapshots/manifests, and settle the run.
No provider is enabled by this change; no API credentials, polling cadence,
coverage, rate-limit terms, or licence permissions are inferred. A configured
minimum interval is an operator-supplied policy value and must be supported by
the provider's current documentation or agreement before activation.

The scheduler uses fixed UTC windows. It does not yet implement provider
webhooks, adaptive backoff from HTTP rate-limit headers, per-endpoint quotas,
fixture-specific refresh cadence, or live-score polling. Those require
provider-specific contracts and evidence.

## Example

```python
from datetime import datetime, timezone
from omegaplus_engine.data.ingestion_ledger import ProviderIngestionLedger
from omegaplus_engine.data.scheduler import (
    ProviderSchedule,
    enqueue_due_provider_runs,
)

schedules = [
    # Values are illustrative only; do not activate without provider approval.
    ProviderSchedule(
        source_id="your-approved-source-id",
        interval_seconds=900,
        minimum_interval_seconds=300,
    )
]
with ProviderIngestionLedger("var/omegaplus-ingestion.sqlite3") as ledger:
    enqueue_due_provider_runs(
        "config/data-sources.json",
        schedules,
        ledger,
        now=datetime.now(timezone.utc),
    )
```
