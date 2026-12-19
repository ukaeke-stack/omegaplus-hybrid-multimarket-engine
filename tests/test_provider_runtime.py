from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.provider_endpoint_policy import ProviderEndpointPolicy
from omegaplus_engine.data.provider_http import HttpResult
from omegaplus_engine.data.provider_runtime import RegisteredHttpCanonicalAdapter
from omegaplus_engine.data.raw_archive import RawResponseArchive
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource


class FakeTransport:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def get(self, url, *, timeout_seconds):
        self.calls.append((url, timeout_seconds))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def source(source_id="approved-source", *, enabled=True):
    return DataSource(
        source_id=source_id,
        provider_name="Example Data Provider",
        source_type="official_api",
        enabled=enabled,
    )


def record(source_id="approved-source", retrieved=None):
    retrieved = retrieved or datetime(2026, 12, 18, tzinfo=timezone.utc)
    return CanonicalMatchV2(
        match_id="match-001",
        competition_id="league-001",
        competition_name="Example League",
        country="Example",
        season="2026",
        round=None,
        match_date=date(2026, 12, 17),
        kickoff_utc=datetime(2026, 12, 17, 15, tzinfo=timezone.utc),
        date_precision="timestamp",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source=source_id,
        retrieved_at_utc=retrieved,
        upstream_source="Example Data Provider",
        upstream_source_url="https://provider.example/docs",
        upstream_licence="provider-approved-terms",
    )


def adapter(tmp_path, transport, parser, *, source_config=None):
    configured_source = source_config or source()
    return RegisteredHttpCanonicalAdapter(
        source=configured_source,
        endpoint_url="https://provider.example/api/results",
        endpoint_policy=ProviderEndpointPolicy({
            configured_source.source_id: frozenset({"provider.example"})
        }),
        archive=RawResponseArchive(tmp_path / "raw"),
        parser=parser,
        capture_id_factory=lambda: "capture-001",
        transport=transport,
    )


def test_registered_adapter_archives_exact_response_before_parsing(tmp_path):
    body = b'{"fixtures":[1,2]}'
    retrieved = datetime(2026, 12, 18, tzinfo=timezone.utc)
    transport = FakeTransport(HttpResult(200, body, {"Content-Type": "application/json"}))
    parsed = []

    def parser(raw, content_type, timestamp):
        parsed.append((raw, content_type, timestamp))
        return [record(retrieved=timestamp)]

    instance = adapter(tmp_path, transport, parser)
    rows = instance(instance.source)

    assert len(rows) == 1
    assert parsed[0][0] == body
    assert instance.last_capture is not None
    assert instance.last_capture.body_path.read_bytes() == body
    RawResponseArchive.verify(instance.last_capture)
    assert len(transport.calls) == 1


def test_parse_failure_keeps_verified_raw_capture_for_replay(tmp_path):
    body = b"malformed provider payload"
    transport = FakeTransport(HttpResult(200, body, {}))

    def parser(*_):
        raise ValueError("provider schema changed")

    instance = adapter(tmp_path, transport, parser)
    with pytest.raises(ValueError, match="schema changed"):
        instance(instance.source)

    assert instance.last_capture is not None
    assert instance.last_capture.body_path.read_bytes() == body
    RawResponseArchive.verify(instance.last_capture)


def test_wrong_source_and_duplicate_rows_are_rejected(tmp_path):
    transport = FakeTransport(HttpResult(200, b"payload", {}))
    instance = adapter(tmp_path, transport, lambda *_: [record("other-source")])
    with pytest.raises(ValueError, match="source identity mismatch"):
        instance(instance.source)

    transport2 = FakeTransport(HttpResult(200, b"payload", {}))
    instance2 = adapter(tmp_path / "duplicate-capture", transport2, lambda *_: [record(), record()])
    with pytest.raises(ValueError, match="duplicate match_id"):
        instance2(instance2.source)


def test_adapter_rejects_different_source_before_network_access(tmp_path):
    transport = FakeTransport(HttpResult(200, b"payload", {}))
    instance = adapter(tmp_path, transport, lambda *_: [record()])
    with pytest.raises(PermissionError, match="different registered source"):
        instance(source("different-source"))
    assert transport.calls == []


def test_disabled_source_cannot_construct_adapter(tmp_path):
    with pytest.raises(PermissionError, match="disabled"):
        adapter(
            tmp_path,
            FakeTransport(HttpResult(200, b"payload", {})),
            lambda *_: [record()],
            source_config=source(enabled=False),
        )
