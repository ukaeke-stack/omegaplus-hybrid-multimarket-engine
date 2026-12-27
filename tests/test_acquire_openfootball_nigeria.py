import importlib.util
import json
from pathlib import Path
import sys

PATH = Path(__file__).resolve().parents[1] / "scripts" / "acquire_openfootball_nigeria.py"
SPEC = importlib.util.spec_from_file_location("acquire_openfootball_nigeria", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)

MANIFEST = Path(__file__).resolve().parents[1] / "data" / "sources" / "openfootball_nigeria_pilot_manifest.json"


def load_manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_manifest_is_pinned_and_contains_four_unique_seasons():
    data = MODULE.validate_manifest(load_manifest())
    assert len(data["entries"]) == 4
    assert len({entry["season"] for entry in data["entries"]}) == 4
    assert data["source_commit"] == "527fc5426e4d0d1156b5d485bc567b827656ba3d"


def test_manifest_rejects_mutable_refs_and_unapproved_paths():
    data = load_manifest()
    data["source_commit"] = "main"
    try:
        MODULE.validate_manifest(data)
    except ValueError as exc:
        assert "immutable commit SHA" in str(exc)
    else:
        raise AssertionError("mutable ref should be rejected")

    data = load_manifest()
    data["entries"][0]["path"] = "africa/other/season.txt"
    try:
        MODULE.validate_manifest(data)
    except ValueError as exc:
        assert "outside the Nigeria" in str(exc)
    else:
        raise AssertionError("non-Nigeria path should be rejected")


def test_manifest_rejects_duplicate_seasons_and_bad_blob_digest():
    data = load_manifest()
    data["entries"][1]["season"] = data["entries"][0]["season"]
    try:
        MODULE.validate_manifest(data)
    except ValueError as exc:
        assert "duplicate season" in str(exc)
    else:
        raise AssertionError("duplicate season should be rejected")

    data = load_manifest()
    data["entries"][0]["git_blob_sha1"] = "not-a-digest"
    try:
        MODULE.validate_manifest(data)
    except ValueError as exc:
        assert "full lowercase SHA-1" in str(exc)
    else:
        raise AssertionError("invalid blob digest should be rejected")


def test_git_blob_hash_uses_git_object_header():
    raw = b"test\n"
    assert MODULE.git_blob_sha1(raw) == "9daeafb9864cf43055ae93beb0afd6c7d144bfa4"


def test_profile_entry_rejects_source_tampering():
    entry = load_manifest()["entries"][0]
    try:
        MODULE.profile_entry(entry, b"tampered", MODULE._load_parser())
    except ValueError as exc:
        assert "Git blob SHA-1 mismatch" in str(exc)
    else:
        raise AssertionError("tampered source must be rejected")


def test_profile_entry_records_raw_hash_and_keeps_training_eligibility_zero():
    raw = (
        b"= Nigeria Professional Football League 2022/2023\n"
        b"\xe2\x96\xaa Matchday 1\n08.01.\n"
        b"  16:00 Home FC v Away FC 1-0\n"
    )
    entry = {
        "season": "2022-23",
        "path": "africa/nigeria/2022-23_ng1.txt",
        "git_blob_sha1": MODULE.git_blob_sha1(raw),
    }
    report = MODULE.profile_entry(entry, raw, MODULE._load_parser())
    assert report["raw_bytes"] == len(raw)
    assert len(report["sha256"]) == 64
    assert report["profile"]["rows"] == 1
    assert report["strict_training_eligible_rows"] == 0
    assert report["matches"][0]["timezone"] is None


def test_acquire_preserves_raw_and_parsed_artifacts_without_canonical_promotion(tmp_path, monkeypatch):
    data = load_manifest()
    data["entries"] = data["entries"][:1]
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    raw = (
        b"= Nigeria | Professional Football League 2007/2008\n"
        b"  Sat Sep 13 2008\n"
        b"  Home FC v Away FC 2-1\n"
    )
    data["entries"][0]["git_blob_sha1"] = MODULE.git_blob_sha1(raw)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(MODULE, "fetch_source", lambda url: raw)
    summary = MODULE.acquire(manifest, tmp_path / "out")
    assert summary["total_parsed_rows"] == 1
    assert summary["strict_training_eligible_rows"] == 0
    assert summary["canonical_store_promotion"] is False
    assert (tmp_path / "out" / "raw" / "2007-08.txt").read_bytes() == raw
    parsed = json.loads((tmp_path / "out" / "parsed" / "2007-08.json").read_text())
    assert parsed["matches"][0]["match_date"] == "2008-09-13"


def test_fetch_source_rejects_credentials_query_and_wrong_host():
    for url in (
        "https://user@raw.githubusercontent.com/openfootball/world/x.txt",
        "https://raw.githubusercontent.com:444/openfootball/world/x.txt",
        "https://raw.githubusercontent.com/openfootball/world/x.txt?token=secret",
        "https://example.com/openfootball/world/x.txt",
    ):
        try:
            MODULE.fetch_source(url)
        except ValueError as exc:
            assert "outside the pinned raw GitHub host" in str(exc)
        else:
            raise AssertionError("unsafe URL must be rejected")


def test_fetch_source_rejects_cross_host_redirect(monkeypatch):
    class FakeHeaders:
        def get(self, name):
            return None
        def get_content_type(self):
            return "text/plain"

    class FakeResponse:
        headers = FakeHeaders()
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def getcode(self):
            return 200
        def geturl(self):
            return "https://attacker.example/payload"
        def read(self, size):
            return b"unexpected"

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    try:
        MODULE.fetch_source(
            "https://raw.githubusercontent.com/openfootball/world/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt"
        )
    except ValueError as exc:
        assert "redirected outside" in str(exc)
    else:
        raise AssertionError("cross-host redirect must be rejected")


def test_fetch_source_rejects_same_host_redirect_to_different_path(monkeypatch):
    class FakeResponse:
        headers = {"Content-Length": "4"}
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def getcode(self):
            return 200
        def geturl(self):
            return ("https://raw.githubusercontent.com/openfootball/world/"
                    "527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/other.txt")
        def read(self, size):
            return b"data"

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    url = ("https://raw.githubusercontent.com/openfootball/world/"
           "527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt")
    try:
        MODULE.fetch_source(url)
    except ValueError as exc:
        assert "exact pinned URL" in str(exc)
    else:
        raise AssertionError("same-host path redirect must be rejected")


def test_fetch_source_rejects_html_and_oversized_content_length(monkeypatch):
    class Headers(dict):
        def get_content_type(self):
            return self.get("Content-Type", "text/plain")

    class FakeResponse:
        def __init__(self, headers):
            self.headers = Headers(headers)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def getcode(self):
            return 200
        def geturl(self):
            return ("https://raw.githubusercontent.com/openfootball/world/"
                    "527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt")
        def read(self, size):
            return b"data"

    url = ("https://raw.githubusercontent.com/openfootball/world/"
           "527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt")
    monkeypatch.setattr(MODULE.urllib.request, "urlopen",
                        lambda *a, **k: FakeResponse({"Content-Type": "text/html"}))
    try:
        MODULE.fetch_source(url)
    except ValueError as exc:
        assert "content type" in str(exc)
    else:
        raise AssertionError("HTML response must be rejected")

    monkeypatch.setattr(MODULE.urllib.request, "urlopen",
                        lambda *a, **k: FakeResponse({
                            "Content-Type": "text/plain",
                            "Content-Length": str(MODULE.MAX_SOURCE_BYTES + 1),
                        }))
    try:
        MODULE.fetch_source(url)
    except ValueError as exc:
        assert "Content-Length" in str(exc)
    else:
        raise AssertionError("oversized declared source must be rejected")



def test_fetch_source_rejects_same_host_path_redirect(monkeypatch):
    class FakeHeaders:
        def get(self, name):
            return "5" if name == "Content-Length" else None
        def get_content_type(self):
            return "text/plain"

    class FakeResponse:
        headers = FakeHeaders()
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def getcode(self):
            return 200
        def geturl(self):
            return "https://raw.githubusercontent.com/openfootball/world/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/other.txt"
        def read(self, size):
            return b"test\n"

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    try:
        MODULE.fetch_source(
            "https://raw.githubusercontent.com/openfootball/world/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt"
        )
    except ValueError as exc:
        assert "exact pinned URL" in str(exc)
    else:
        raise AssertionError("same-host path redirect must be rejected")


def test_fetch_source_rejects_oversized_declared_content_length(monkeypatch):
    class FakeHeaders:
        def get(self, name):
            return str(MODULE.MAX_SOURCE_BYTES + 1) if name == "Content-Length" else None
        def get_content_type(self):
            return "text/plain"

    class FakeResponse:
        headers = FakeHeaders()
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def getcode(self):
            return 200
        def geturl(self):
            return "https://raw.githubusercontent.com/openfootball/world/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt"
        def read(self, size):
            raise AssertionError("oversized response must be rejected before reading")

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    try:
        MODULE.fetch_source(
            "https://raw.githubusercontent.com/openfootball/world/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt"
        )
    except ValueError as exc:
        assert "Content-Length" in str(exc)
    else:
        raise AssertionError("oversized response must be rejected")


def test_fetch_source_rejects_unexpected_content_type(monkeypatch):
    class FakeHeaders:
        def get(self, name):
            return None
        def get_content_type(self):
            return "text/html"

    class FakeResponse:
        headers = FakeHeaders()
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def getcode(self):
            return 200
        def geturl(self):
            return "https://raw.githubusercontent.com/openfootball/world/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt"
        def read(self, size):
            return b"<html>not data</html>"

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    try:
        MODULE.fetch_source(
            "https://raw.githubusercontent.com/openfootball/world/527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/2007-08_ng1.txt"
        )
    except ValueError as exc:
        assert "unexpected content type" in str(exc)
    else:
        raise AssertionError("HTML response must be rejected")



def test_manifest_rejects_unbounded_or_mislabelled_entries():
    data = load_manifest()
    data["entries"] = data["entries"] * 5
    try:
        MODULE.validate_manifest(data)
    except ValueError as exc:
        assert "16-season acquisition bound" in str(exc)
    else:
        raise AssertionError("oversized manifest should be rejected")

    data = load_manifest()
    data["entries"][0]["path"] = "africa/nigeria/2008-09_ng1.txt"
    try:
        MODULE.validate_manifest(data)
    except ValueError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("season/path mismatch should be rejected")


def test_atomic_write_replaces_complete_file_and_leaves_no_temp_file(tmp_path):
    target = tmp_path / "nested" / "artifact.json"
    target.parent.mkdir()
    target.write_bytes(b"old")
    MODULE.atomic_write(target, b"new-complete-payload")
    assert target.read_bytes() == b"new-complete-payload"
    assert sorted(p.name for p in target.parent.iterdir()) == ["artifact.json"]


def test_failed_refresh_invalidates_previous_completion_marker(tmp_path, monkeypatch):
    output = tmp_path / "out"
    output.mkdir()
    marker = output / "summary.json"
    marker.write_text('{"old": true}', encoding="utf-8")
    calls = {"count": 0}

    def fetch(url):
        calls["count"] += 1
        if calls["count"] == 1:
            return b"first-season"
        raise RuntimeError("simulated source outage")

    def profile(entry, raw, parser):
        return {
            "raw_bytes": len(raw),
            "sha256": "a" * 64,
            "profile": {
                "rows": 0, "dated_rows": 0, "timed_rows": 0,
                "timezone_known_rows": 0, "duplicate_candidate_groups": 0,
                "conflicting_duplicate_groups": 0,
            },
        }

    monkeypatch.setattr(MODULE, "fetch_source", fetch)
    monkeypatch.setattr(MODULE, "profile_entry", profile)
    try:
        MODULE.acquire(MANIFEST, output)
    except RuntimeError as exc:
        assert "simulated source outage" in str(exc)
    else:
        raise AssertionError("simulated outage should abort acquisition")

    assert not marker.exists()
    assert (output / "raw" / "2007-08.txt").read_bytes() == b"first-season"


def test_atomic_write_failure_preserves_previous_file_and_cleans_temp(tmp_path, monkeypatch):
    target = tmp_path / "artifact.json"
    target.write_bytes(b"previous-complete-value")

    def fail_replace(source, destination):
        raise OSError("simulated atomic replace failure")

    monkeypatch.setattr(MODULE.os, "replace", fail_replace)
    try:
        MODULE.atomic_write(target, b"new-value")
    except OSError as exc:
        assert "simulated atomic replace failure" in str(exc)
    else:
        raise AssertionError("replace failure should propagate")

    assert target.read_bytes() == b"previous-complete-value"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["artifact.json"]


def test_fetch_source_rejects_nonseason_archive_path():
    url = (
        "https://raw.githubusercontent.com/openfootball/world/"
        "527fc5426e4d0d1156b5d485bc567b827656ba3d/africa/nigeria/not-a-season.txt"
    )
    try:
        MODULE.fetch_source(url)
    except ValueError as exc:
        assert "Nigeria season path" in str(exc)
    else:
        raise AssertionError("non-season archive path must be rejected")
