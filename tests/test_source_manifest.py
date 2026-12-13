import hashlib
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.source_manifest import build_source_file_manifest


NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def test_manifest_fingerprints_original_file_and_normalizes_timestamp(tmp_path):
    source = tmp_path / "provider-export.csv"
    content = b"match_id,score\nfixture-1,2-1\n"
    source.write_bytes(content)

    manifest = build_source_file_manifest(
        source,
        provider="  provider-a  ",
        retrieved_at_utc=NOW,
        record_count=1,
        chunk_size=5,
    )

    assert manifest.provider == "provider-a"
    assert manifest.file_name == "provider-export.csv"
    assert manifest.sha256 == hashlib.sha256(content).hexdigest()
    assert manifest.byte_size == len(content)
    assert manifest.record_count == 1
    assert manifest.to_dict()["retrieved_at_utc"] == NOW.isoformat()
    assert source.read_bytes() == content


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"provider": "", "retrieved_at_utc": NOW, "record_count": 1}, "provider"),
        ({"provider": "source", "retrieved_at_utc": datetime(2026, 1, 1), "record_count": 1}, "timezone-aware"),
        ({"provider": "source", "retrieved_at_utc": NOW, "record_count": -1}, "non-negative"),
        ({"provider": "source", "retrieved_at_utc": NOW, "record_count": 1, "chunk_size": 0}, "positive"),
    ],
)
def test_manifest_rejects_invalid_metadata(tmp_path, kwargs, message):
    source = tmp_path / "source.csv"
    source.write_text("data", encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        build_source_file_manifest(source, **kwargs)


def test_manifest_rejects_missing_file(tmp_path):
    with pytest.raises(ValueError, match="existing regular file"):
        build_source_file_manifest(
            tmp_path / "missing.csv",
            provider="source",
            retrieved_at_utc=NOW,
            record_count=0,
        )
