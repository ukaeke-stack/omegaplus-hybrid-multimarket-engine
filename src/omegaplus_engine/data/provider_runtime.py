"""Registered HTTP-to-canonical-v2 adapter with archive-before-parse ordering.

This is a composition boundary, not a provider-specific parser. It binds an
already-reviewed source, endpoint allowlist, transport, immutable raw archive,
and strict parser into the adapter contract used by ingestion_coordinator.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable
from uuid import uuid4

from omegaplus_engine.data.provider_endpoint_policy import ProviderEndpointPolicy
from omegaplus_engine.data.provider_http import (
    HttpTransport,
    ProviderHttpConfig,
    RetryingProviderHttpClient,
)
from omegaplus_engine.data.raw_archive import RawResponseArchive, RawResponseCapture
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource, require_source_permission


CanonicalParser = Callable[[bytes, str, datetime], list[CanonicalMatchV2]]


class RegisteredHttpCanonicalAdapter:
    """Fetch one approved endpoint, archive exact bytes, then parse canonical rows."""

    def __init__(
        self,
        *,
        source: DataSource,
        endpoint_url: str,
        endpoint_policy: ProviderEndpointPolicy,
        archive: RawResponseArchive,
        parser: CanonicalParser,
        capture_id_factory: Callable[[], str] | None = None,
        transport: HttpTransport | None = None,
        http_config: ProviderHttpConfig | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        require_source_permission(source, "acquisition")
        if not callable(parser):
            raise ValueError("parser must be callable")
        if not isinstance(archive, RawResponseArchive):
            raise TypeError("archive must be a RawResponseArchive")
        self.source = source
        self.source_id = source.source_id
        self.endpoint_url = endpoint_url
        self.archive = archive
        self.parser = parser
        self.capture_id_factory = capture_id_factory or (lambda: uuid4().hex)
        kwargs = {}
        if transport is not None:
            kwargs["transport"] = transport
        if http_config is not None:
            kwargs["config"] = http_config
        if sleep is not None:
            kwargs["sleep"] = sleep
        self.client = RetryingProviderHttpClient(
            source=source,
            endpoint_policy=endpoint_policy,
            **kwargs,
        )
        self.last_capture: RawResponseCapture | None = None

    def __call__(self, source: DataSource) -> list[CanonicalMatchV2]:
        """Implement the ingestion coordinator's adapter callable contract."""
        require_source_permission(source, "acquisition")
        if source.source_id != self.source_id:
            raise PermissionError("adapter cannot be invoked for a different registered source")
        capture_id = self.capture_id_factory()
        response = self.client.fetch_response(self.endpoint_url, capture_id=capture_id)

        # Archive and verify exact bytes before parser execution. If parsing fails,
        # the immutable response remains available for diagnosis and safe replay.
        capture = self.archive.store(
            self.source_id,
            response.capture_id,
            response.body,
            content_type=response.content_type,
            retrieved_at_utc=response.retrieved_at_utc,
            metadata=response.metadata,
        )
        self.archive.verify(capture)
        self.last_capture = capture

        records = self.parser(
            response.body,
            response.content_type,
            response.retrieved_at_utc,
        )
        if not isinstance(records, list):
            raise TypeError("canonical parser must return a list")
        if not records:
            raise ValueError("canonical parser returned no records")
        if any(not isinstance(record, CanonicalMatchV2) for record in records):
            raise TypeError("canonical parser must return CanonicalMatchV2 records")
        wrong_source = sorted({record.source for record in records if record.source != self.source_id})
        if wrong_source:
            raise ValueError(
                "canonical parser source identity mismatch: "
                f"expected {self.source_id!r}, got {wrong_source!r}"
            )
        identifiers = [record.match_id for record in records]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("canonical parser returned duplicate match_id values")
        return records
