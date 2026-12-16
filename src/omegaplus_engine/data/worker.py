"""Ledger-backed worker for explicitly registered historical adapters.

The worker consumes queued runs only. It does not discover providers, create
credentials, infer licence permissions, or call arbitrary network endpoints.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

from omegaplus_engine.data.adapters import HistoricalMatchAdapter
from omegaplus_engine.data.ingestion_ledger import (
    IngestionClaim,
    IngestionRun,
    ProviderIngestionLedger,
)
from omegaplus_engine.data.manifest import sha256_file
from omegaplus_engine.data.pipeline import import_registered_source
from omegaplus_engine.data.source_registry import (
    load_source_registry,
    require_source_permission,
)


def process_next_provider_run(
    ledger: ProviderIngestionLedger,
    *,
    worker_id: str,
    registry_path: str | Path,
    adapters: Mapping[str, HistoricalMatchAdapter],
    output_root: str | Path,
    lease_seconds: int = 300,
) -> IngestionRun | None:
    """Claim and process one due run; return None when the queue is empty.

    Adapter instances are explicitly injected by the deployment. A claimed
    source must be registered, acquisition-enabled, and mapped to an adapter
    whose source_id exactly matches the run. Output is isolated by run ID.
    """
    claim = ledger.claim_next(worker_id, lease_seconds=lease_seconds)
    if claim is None:
        return None
    return _process_claim(
        claim,
        ledger,
        registry_path=registry_path,
        adapters=adapters,
        output_root=output_root,
        worker_id=worker_id,
    )


def _process_claim(
    claim: IngestionClaim,
    ledger: ProviderIngestionLedger,
    *,
    registry_path: str | Path,
    adapters: Mapping[str, HistoricalMatchAdapter],
    output_root: str | Path,
    worker_id: str,
) -> IngestionRun:
    run = claim.run
    try:
        registry = load_source_registry(registry_path)
        source = registry.get(run.source_id)
        if source is None:
            raise ValueError(f"queued source is not registered: {run.source_id}")
        require_source_permission(source, "acquisition")

        adapter = adapters.get(run.source_id)
        if adapter is None:
            raise ValueError(f"no explicitly configured adapter for source: {run.source_id}")
        if adapter.source_id != run.source_id:
            raise ValueError("adapter source_id does not match queued source")

        destination = (Path(output_root) / run.source_id / run.run_id\n                      / f"attempt-{run.attempt_count:03d}")
        artifacts = import_registered_source(adapter, registry_path, destination)
        manifest = artifacts.manifest_path
        result = {
            "source_id": run.source_id,
            "row_count": artifacts.row_count,
            "dataset_path": str(artifacts.dataset_path),
            "dataset_sha256": sha256_file(artifacts.dataset_path),
            "manifest_path": str(manifest),
            "manifest_sha256": sha256_file(manifest),
            "quality_json_path": str(artifacts.quality_json_path),
            "quality_markdown_path": str(artifacts.quality_markdown_path),
        }
        return ledger.complete(run.run_id, worker_id, claim.lease_token, result)
    except Exception as exc:
        # Store a bounded diagnostic, not credentials or raw provider payloads.
        diagnostic = f"{type(exc).__name__}: {exc}"[:2000]
        return ledger.fail(run.run_id, worker_id, claim.lease_token, diagnostic)
