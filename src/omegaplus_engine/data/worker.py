"""Ledger-backed worker for explicitly registered historical adapters."""
from __future__ import annotations

from pathlib import Path
import threading
from typing import Mapping

from omegaplus_engine.data.adapters import HistoricalMatchAdapter
from omegaplus_engine.data.ingestion_ledger import (
    IngestionClaim,
    IngestionRun,
    ProviderIngestionLedger,
)
from omegaplus_engine.data.manifest import sha256_file
from omegaplus_engine.data.pipeline import import_registered_source
from omegaplus_engine.data.raw_archive import ImmutableSourceArtifactArchive
from omegaplus_engine.data.source_registry import (
    load_source_registry,
    require_source_permission,
)


class _LeaseHeartbeat:
    """Extend a claimed run's lease while synchronous adapter work is active."""

    def __init__(
        self,
        ledger: ProviderIngestionLedger,
        claim: IngestionClaim,
        worker_id: str,
        lease_seconds: int,
    ) -> None:
        self.ledger = ledger
        self.claim = claim
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.interval = max(0.1, lease_seconds / 3)
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.error: Exception | None = None

    def __enter__(self) -> "_LeaseHeartbeat":
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def _run(self) -> None:
        while not self.stop_event.wait(self.interval):
            try:
                self.ledger.heartbeat(
                    self.claim.run.run_id,
                    self.worker_id,
                    self.claim.lease_token,
                    lease_seconds=self.lease_seconds,
                )
            except Exception as exc:  # surfaced to the owning worker thread
                self.error = exc
                self.stop_event.set()

    def __exit__(self, *_: object) -> None:
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join()

    def raise_if_failed(self) -> None:
        if self.error is not None:
            raise RuntimeError("provider ingestion lease heartbeat failed") from self.error


def process_next_provider_run(
    ledger: ProviderIngestionLedger,
    *,
    worker_id: str,
    registry_path: str | Path,
    adapters: Mapping[str, HistoricalMatchAdapter],
    output_root: str | Path,
    lease_seconds: int = 300,
) -> IngestionRun | None:
    """Claim and process one due run; return None when the queue is empty."""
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
        lease_seconds=lease_seconds,
    )


def _process_claim(
    claim: IngestionClaim,
    ledger: ProviderIngestionLedger,
    *,
    registry_path: str | Path,
    adapters: Mapping[str, HistoricalMatchAdapter],
    output_root: str | Path,
    worker_id: str,
    lease_seconds: int,
) -> IngestionRun:
    run = claim.run
    try:
        with _LeaseHeartbeat(ledger, claim, worker_id, lease_seconds) as heartbeat:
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

            destination = (
                Path(output_root)
                / run.source_id
                / run.run_id
                / f"attempt-{run.attempt_count:03d}"
            )
            source_path = getattr(adapter, "path", None)
            if source_path is None:
                raise ValueError("adapter must expose an acquired source artifact path")
            archived = ImmutableSourceArtifactArchive(
                Path(output_root) / "_raw_source_archive"
            ).archive_file(source_path, source_id=run.source_id)
            artifacts = import_registered_source(adapter, registry_path, destination)
            manifest = artifacts.manifest_path
            import json
            manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
            if manifest_data.get("source_sha256") != archived.sha256:
                raise ValueError("source file changed between archive and canonical import")
            result = {
                "source_id": run.source_id,
                "raw_source_sha256": archived.sha256,
                "raw_source_path": str(archived.blob_path),
                "raw_source_metadata_path": str(archived.metadata_path),
                "raw_source_byte_count": archived.byte_count,
                "row_count": artifacts.row_count,
                "dataset_path": str(artifacts.dataset_path),
                "dataset_sha256": sha256_file(artifacts.dataset_path),
                "manifest_path": str(manifest),
                "manifest_sha256": sha256_file(manifest),
                "quality_json_path": str(artifacts.quality_json_path),
                "quality_markdown_path": str(artifacts.quality_markdown_path),
            }
            heartbeat.raise_if_failed()
        return ledger.complete(run.run_id, worker_id, claim.lease_token, result)
    except Exception as exc:
        diagnostic = f"{type(exc).__name__}: {exc}"[:2000]
        return ledger.fail(run.run_id, worker_id, claim.lease_token, diagnostic)
