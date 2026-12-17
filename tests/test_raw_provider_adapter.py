from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.raw_adapters import ArchivedResponseAdapter, RawProviderResponse
from omegaplus_engine.data.raw_archive import RawResponseArchive


@dataclass
class FakeRecord:
    match_id: str
    source: str


class FakeProvider:
    source_id = "approved-demo"

    def __init__(self, response):
        self.response = response

    def fetch_response(self):
        return self.response


def test_adapter_archives_and_verifies_before_parser_runs(tmp_path):
    body = b'{"matches":[{"id":"fixture-1"}]}'
    response = RawProviderResponse(
        capture_id="batch-001", body=body, content_type="application/json",
        retrieved_at_utc=datetime(2026, 12, 17, tzinfo=timezone.utc),
        metadata={"http_status": 200, "endpoint_id": "results-v1"},
    )
    archive = RawResponseArchive(tmp_path)
    observed = []

    def parser(raw_body, content_type):
        assert raw_body == body
        assert content_type == "application/json"
        assert len(list(tmp_path.glob("approved-demo/captures/*.json"))) == 1
        assert len(list(tmp_path.glob("approved-demo/blobs/*/*.body"))) == 1
        observed.append(True)
        return [FakeRecord("fixture-1", "approved-demo")]

    adapter = ArchivedResponseAdapter(FakeProvider(response), archive, parser)
    records = adapter.fetch_matches()
    assert observed == [True]
    assert records[0].match_id == "fixture-1"
    assert adapter.path.read_bytes() == body
    archive.verify(adapter.capture)


def test_parser_failure_does_not_lose_archived_raw_response(tmp_path):
    response = RawProviderResponse(
        capture_id="batch-parser-fails", body=b"not valid provider payload",
        content_type="application/json",
        retrieved_at_utc=datetime(2026, 12, 17, tzinfo=timezone.utc),
    )
    adapter = ArchivedResponseAdapter(
        FakeProvider(response), RawResponseArchive(tmp_path),
        lambda _body, _content_type: (_ for _ in ()).throw(ValueError("parse failed")),
    )
    with pytest.raises(ValueError, match="parse failed"):
        adapter.fetch_matches()
    assert adapter.path.read_bytes() == response.body


def test_adapter_rejects_records_with_wrong_source_provenance(tmp_path):
    response = RawProviderResponse(
        capture_id="batch-wrong-source", body=b"payload",
        content_type="application/octet-stream",
        retrieved_at_utc=datetime(2026, 12, 17, tzinfo=timezone.utc),
    )
    adapter = ArchivedResponseAdapter(
        FakeProvider(response), RawResponseArchive(tmp_path),
        lambda _body, _content_type: [FakeRecord("fixture-1", "unregistered-source")],
    )
    with pytest.raises(ValueError, match="registered source_id"):
        adapter.fetch_matches()
    assert adapter.path.read_bytes() == response.body


def test_adapter_rejects_non_list_parser_result(tmp_path):
    response = RawProviderResponse(
        capture_id="batch-not-list", body=b"payload",
        content_type="application/octet-stream",
        retrieved_at_utc=datetime(2026, 12, 17, tzinfo=timezone.utc),
    )
    adapter = ArchivedResponseAdapter(
        FakeProvider(response), RawResponseArchive(tmp_path),
        lambda _body, _content_type: None,
    )
    with pytest.raises(TypeError, match="must return a list"):
        adapter.fetch_matches()
