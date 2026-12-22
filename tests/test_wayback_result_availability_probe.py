import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pytest
from unittest.mock import patch

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "wayback_result_availability_probe.py"
SPEC = importlib.util.spec_from_file_location("wayback_result_availability_probe", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class WaybackEvidenceProbeTests(unittest.TestCase):
    def test_result_page_requires_both_teams_and_score(self):
        page = b"<html><body>Arsenal 2 - 1 Chelsea</body></html>"
        self.assertTrue(MODULE.page_contains_result(page, "Arsenal", "Chelsea", "2-1"))
        self.assertFalse(MODULE.page_contains_result(page, "Arsenal", "Liverpool", "2-1"))
        self.assertFalse(MODULE.page_contains_result(page, "Arsenal", "Chelsea", "3-1"))

    def test_result_page_decodes_html_entities_and_casefolds(self):
        page = b"<html><body>ARSENAL 2 &#45; 1 CHELSEA</body></html>"
        self.assertTrue(MODULE.page_contains_result(page, "Arsenal", "Chelsea", "2-1"))

    def test_kickoff_requires_timezone(self):
        with self.assertRaises(ValueError):
            MODULE.parse_aware_utc("2025-05-11T12:15:00")

    def test_manifest_retains_nonmatching_capture_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            manifest.write_text(
                "match_id,kickoff_utc,home_team,away_team,score,official_result_url\n"
                "m1,2025-05-11T12:15:00Z,Barcelona,Real Madrid,4-3,https://example.org/match\n",
                encoding="utf-8",
            )
            captures = [{
                "timestamp": "20250511150000", "original": "https://example.org/match",
                "digest": "abc123", "length": "500", "statuscode": "200", "mimetype": "text/html",
            }]
            with patch.object(MODULE, "query_cdx", return_value=captures), patch.object(
                MODULE, "fetch_bytes", return_value=b"<html>Barcelona Real Madrid 0-0</html>"
            ):
                report = MODULE.audit_manifest(manifest, root / "out", delay_seconds=0)
            item = report["records"][0]
            self.assertFalse(item["evidence_found"])
            self.assertEqual(item["capture_count"], 1)
            self.assertEqual(item["capture_audit"][0]["cdx_digest"], "abc123")
            saved = json.loads((root / "out" / "wayback_result_availability_audit.json").read_text())
            self.assertEqual(saved["strict_training_eligible_rows"], 0)

    def test_manifest_selects_earliest_matching_capture_and_preserves_all(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            manifest.write_text(
                "match_id,kickoff_utc,home_team,away_team,score,official_result_url\n"
                "m1,2025-05-11T12:15:00Z,Barcelona,Real Madrid,4-3,https://example.org/match\n",
                encoding="utf-8",
            )
            captures = [
                {"timestamp": "20250511130000", "original": "https://example.org/match", "digest": "first", "length": "100"},
                {"timestamp": "20250511140000", "original": "https://example.org/match", "digest": "second", "length": "120"},
            ]
            bodies = [
                b"<html>Barcelona Real Madrid 4-3</html>",
                b"<html>Barcelona Real Madrid 4-3</html>",
            ]
            with patch.object(MODULE, "query_cdx", return_value=captures), patch.object(
                MODULE, "fetch_bytes", side_effect=bodies
            ):
                report = MODULE.audit_manifest(manifest, root / "out", delay_seconds=0)
            item = report["records"][0]
            self.assertTrue(item["evidence_found"])
            self.assertEqual(item["matching_capture_count"], 2)
            self.assertEqual(item["earliest_observed_capture_utc"], "2025-05-11T13:00:00+00:00")
            self.assertEqual(len(item["capture_audit"]), 2)
            self.assertEqual(report["strict_training_eligible_rows"], 0)



def test_cdx_network_failure_is_recorded_without_losing_audit_report(tmp_path, monkeypatch):
    import urllib.error

    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "match_id,kickoff_utc,home_team,away_team,score,official_result_url\n"
        "m1,2025-05-11T12:15:00Z,Barcelona,Real Madrid,4-3,https://example.org/match\n",
        encoding="utf-8",
    )

    def fail_fetch(*args, **kwargs):
        raise urllib.error.URLError("temporary archive timeout")

    monkeypatch.setattr(MODULE, "fetch_bytes", fail_fetch)
    report = MODULE.audit_manifest(manifest, tmp_path / "report", delay_seconds=0)
    assert report["cdx_query_errors"] == 1
    assert report["captures_returned"] == 0
    assert report["strict_training_eligible_rows"] == 0
    saved = tmp_path / "report" / "wayback_result_availability_audit.json"
    assert saved.exists()
    record = __import__("json").loads(saved.read_text())["records"][0]
    assert "temporary archive timeout" in record["cdx_query_error"]


def test_fetch_bytes_rejects_zero_retry_attempts():
    import pytest

    with pytest.raises(ValueError, match="at least one"):
        MODULE.fetch_bytes("https://example.org", attempts=0)


def test_result_match_requires_local_context_not_terms_scattered_across_page():
    page = (
        b"<html><body>Arsenal navigation Chelsea table "
        + (b"unrelated content " * 100)
        + b"final score 2-1</body></html>"
    )
    assert MODULE.find_result_context(page, "Arsenal", "Chelsea", "2-1") is None


def test_result_context_returns_a_bounded_review_snippet():
    page = b"<html><body>Match report: Arsenal 2 - 1 Chelsea, full time.</body></html>"
    snippet = MODULE.find_result_context(page, "Arsenal", "Chelsea", "2-1")
    assert snippet is not None
    assert "arsenal" in snippet
    assert "chelsea" in snippet
    assert "2 - 1" in snippet


if __name__ == "__main__":
    unittest.main()



def test_review_queue_exports_only_pending_candidates_and_no_candidate_rows(tmp_path, monkeypatch):
    import csv

    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "match_id,kickoff_utc,home_team,away_team,score,official_result_url\n"
        "m1,2025-05-11T12:15:00Z,Barcelona,Real Madrid,4-3,https://example.org/m1\n"
        "m2,2025-05-12T12:15:00Z,Arsenal,Chelsea,2-0,https://example.org/m2\n",
        encoding="utf-8",
    )
    captures = {
        "https://example.org/m1": [{
            "timestamp": "20250511130000", "original": "https://example.org/m1",
            "digest": "digest-m1", "length": "200",
        }],
        "https://example.org/m2": [],
    }
    monkeypatch.setattr(
        MODULE, "query_cdx", lambda url, kickoff: captures[url]
    )
    monkeypatch.setattr(
        MODULE, "fetch_bytes",
        lambda url: b"<html>Barcelona 4-3 Real Madrid full time</html>",
    )
    MODULE.audit_manifest(manifest, tmp_path / "out", delay_seconds=0)
    queue = tmp_path / "out" / "availability_evidence_review_queue.csv"
    with queue.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    assert rows[0]["review_status"] == "pending"
    assert rows[0]["evidence_class"] == "ARCHIVE_CAPTURE_UPPER_BOUND"
    assert rows[0]["reviewer_id"] == ""
    assert rows[0]["cdx_digest"] == "digest-m1"
    assert rows[1]["review_status"] == "no_candidate"
    assert rows[1]["availability_bound_at_utc"] == ""


def test_cdx_query_follows_resume_key_pages(monkeypatch):
    import json
    from urllib.parse import parse_qs, urlparse

    responses = [
        [["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"],
         ["example)/", "20250511130000", "https://example.org/m1", "text/html", "200", "d1", "100"],
         [], ["opaque-resume-token"]],
        [["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"],
         ["example)/", "20250511140000", "https://example.org/m1", "text/html", "200", "d2", "110"]],
    ]
    requested = []

    def fake_fetch(url, **kwargs):
        requested.append(parse_qs(urlparse(url).query))
        return json.dumps(responses.pop(0)).encode()

    monkeypatch.setattr(MODULE, "fetch_bytes", fake_fetch)
    rows = MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")
    captures = [row for row in rows if not row.get("_cdx_metadata")]
    meta = next(row for row in rows if row.get("_cdx_metadata"))
    assert [row["digest"] for row in captures] == ["d1", "d2"]
    assert meta["pages_fetched"] == "2"
    assert meta["resume_key_used"] == "true"
    assert requested[1]["resumeKey"] == ["opaque-resume-token"]
    assert requested[0]["fl"] == ["urlkey,timestamp,original,mimetype,statuscode,digest,length"]


def test_cdx_query_flags_safety_cap(monkeypatch):
    import json
    from urllib.parse import parse_qs, urlparse

    header = ["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]
    calls = []

    def fake_fetch(url, **kwargs):
        query = parse_qs(urlparse(url).query)
        calls.append(query)
        return json.dumps([header, ["example)/", "20250511130000", "https://example.org/m1",
                                   "text/html", "200", "d", "100"], [],
                           [f"resume-{len(calls)}"]]).encode()

    monkeypatch.setattr(MODULE, "CDX_MAX_PAGES", 2)
    monkeypatch.setattr(MODULE, "fetch_bytes", fake_fetch)
    rows = MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")
    meta = next(row for row in rows if row.get("_cdx_metadata"))
    assert len(calls) == 2
    assert meta["pages_fetched"] == "2"
    assert meta["page_limit_reached"] == "true"
    assert meta["resume_key_used"] == "true"



def test_cdx_query_rejects_repeated_resume_key(monkeypatch):
    import json
    import pytest

    header = ["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]
    payload = json.dumps([header, [], ["same-token"]]).encode()
    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: payload)
    with pytest.raises(RuntimeError, match="resume key repeated"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


def test_cdx_query_rejects_unexpected_json_header(monkeypatch):
    import pytest

    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: b'{"unexpected": "object"}')
    with pytest.raises(ValueError, match="expected a list"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


def test_cdx_query_rejects_unexpected_json_header_shape(monkeypatch):
    import json
    import pytest

    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: json.dumps([{"bad": "header"}]).encode())
    with pytest.raises(ValueError, match="Unexpected CDX JSON response header"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


def test_cdx_query_reports_empty_result_without_claiming_truncation(monkeypatch):
    import json

    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: json.dumps([]).encode())
    rows = MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")
    assert len(rows) == 1
    meta = rows[0]
    assert meta["_cdx_metadata"] is True
    assert meta["pages_fetched"] == "0"
    assert meta["page_limit_reached"] == "false"
    assert meta["resume_key_used"] == "false"


def test_cdx_query_rejects_malformed_capture_row(monkeypatch):
    import json
    import pytest

    header = ["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]
    payload = [header, ["key", "20250511130000"]]
    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: json.dumps(payload).encode())
    with pytest.raises(ValueError, match="field count mismatch"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


def test_cdx_query_rejects_multiple_resume_keys_in_one_page(monkeypatch):
    import json
    import pytest

    header = ["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]
    payload = [header, [], ["resume-a"], ["resume-b"]]
    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: json.dumps(payload).encode())
    with pytest.raises(ValueError, match="multiple resume keys"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


@pytest.mark.parametrize("payload", [None, False, 0, ""])
def test_cdx_query_rejects_falsy_non_list_json_responses(monkeypatch, payload):
    import json
    import pytest

    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: json.dumps(payload).encode())
    with pytest.raises(ValueError, match="expected a list"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


def test_fetch_bytes_retries_transient_url_error_and_returns_response(monkeypatch):
    from urllib.error import URLError
    from unittest.mock import Mock

    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = b"archived page"
    opener = Mock(side_effect=[URLError("temporary outage"), response])
    monkeypatch.setattr(MODULE, "urlopen", opener)
    monkeypatch.setattr(MODULE.time, "sleep", lambda _: None)

    assert MODULE.fetch_bytes("https://example.org/page", attempts=2) == b"archived page"
    assert opener.call_count == 2


def test_fetch_bytes_does_not_retry_permanent_http_error(monkeypatch):
    from urllib.error import HTTPError
    from unittest.mock import Mock

    opener = Mock(side_effect=HTTPError(
        "https://example.org/page", 404, "not found", {}, None
    ))
    monkeypatch.setattr(MODULE, "urlopen", opener)

    with pytest.raises(HTTPError):
        MODULE.fetch_bytes("https://example.org/page", attempts=3)
    assert opener.call_count == 1


def test_fetch_bytes_rejects_zero_attempts():
    with pytest.raises(ValueError, match="attempts must be at least one"):
        MODULE.fetch_bytes("https://example.org/page", attempts=0)




def test_fetch_bytes_rejects_oversized_response(monkeypatch):
    from unittest.mock import Mock

    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = b"12345"
    monkeypatch.setattr(MODULE, "urlopen", Mock(return_value=response))

    with pytest.raises(ValueError, match="exceeds maximum size"):
        MODULE.fetch_bytes("https://example.org/page", max_bytes=4)
    response.read.assert_called_once_with(5)


@pytest.mark.parametrize("max_bytes", [0, -1, True, 1.5])
def test_fetch_bytes_rejects_invalid_response_size_limit(max_bytes):
    with pytest.raises(ValueError, match="max_bytes must be a positive integer"):
        MODULE.fetch_bytes("https://example.org/page", max_bytes=max_bytes)


def test_cdx_query_rejects_non_string_capture_fields(monkeypatch):
    import json

    header = ["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]
    row = ["key", "20250511130000", "https://example.org/m1", "text/html", "200", None, "100"]
    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: json.dumps([header, row]).encode())
    with pytest.raises(ValueError, match="fields must be strings"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


def test_cdx_query_rejects_invalid_capture_timestamp(monkeypatch):
    import json

    header = ["urlkey", "timestamp", "original", "mimetype", "statuscode", "digest", "length"]
    row = ["key", "not-a-timestamp", "https://example.org/m1", "text/html", "200", "d", "100"]
    monkeypatch.setattr(MODULE, "fetch_bytes", lambda *args, **kwargs: json.dumps([header, row]).encode())
    with pytest.raises(ValueError, match="invalid capture timestamp"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


def test_cdx_query_rejects_header_missing_required_columns(monkeypatch):
    import json

    monkeypatch.setattr(
        MODULE, "fetch_bytes",
        lambda *args, **kwargs: json.dumps([["timestamp", "original"]]).encode(),
    )
    with pytest.raises(ValueError, match="response header"):
        MODULE.query_cdx("https://example.org/m1", "2025-05-11T12:15:00Z")


@pytest.mark.parametrize(
    "row, message",
    [
        ("m1,2025-05-11T12:15:00Z,Barcelona,Real Madrid,won,https://example.org/m1", "invalid full-time score"),
        ("m1,2025-05-11T12:15:00Z,Barcelona,Real Madrid,4-3,http://example.org/m1", "absolute HTTPS"),
        ("m1,2025-05-11T12:15:00,Barcelona,Real Madrid,4-3,https://example.org/m1", "timezone"),
    ],
)
def test_manifest_rejects_invalid_rows_before_archive_queries(tmp_path, monkeypatch, row, message):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "match_id,kickoff_utc,home_team,away_team,score,official_result_url\n"
        + row + "\n",
        encoding="utf-8",
    )
    queried = []
    monkeypatch.setattr(MODULE, "query_cdx", lambda *args, **kwargs: queried.append(args))
    with pytest.raises(ValueError, match=message):
        MODULE.audit_manifest(manifest, tmp_path / "out", delay_seconds=0)
    assert not queried


def test_manifest_rejects_duplicate_match_ids_before_network_access(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest.csv"
    row = "m1,2025-05-11T12:15:00Z,Barcelona,Real Madrid,4-3,https://example.org/m1"
    manifest.write_text(
        "match_id,kickoff_utc,home_team,away_team,score,official_result_url\n"
        + row + "\n" + row + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(MODULE, "query_cdx", lambda *args, **kwargs: pytest.fail("network query before full validation"))
    with pytest.raises(ValueError, match="duplicates match_id"):
        MODULE.audit_manifest(manifest, tmp_path / "out", delay_seconds=0)


def test_manifest_rejects_missing_required_header(tmp_path):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("match_id,kickoff_utc,home_team\nm1,2025-05-11T12:15:00Z,Barcelona\n")
    with pytest.raises(ValueError, match="missing required columns"):
        MODULE.load_manifest_rows(manifest)


def test_manifest_rejects_empty_file_and_invalid_delay(tmp_path):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("match_id,kickoff_utc,home_team,away_team,score,official_result_url\n")
    with pytest.raises(ValueError, match="no match rows"):
        MODULE.load_manifest_rows(manifest)
    with pytest.raises(ValueError, match="finite non-negative"):
        MODULE.audit_manifest(manifest, tmp_path / "out", delay_seconds=float("nan"))


def test_manifest_requires_unique_header_names(tmp_path):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "match_id,kickoff_utc,home_team,away_team,score,score,official_result_url\n"
    )
    with pytest.raises(ValueError, match="unique"):
        MODULE.load_manifest_rows(manifest)


@pytest.mark.parametrize("page", [
    b"<html><body>Arsenal Women 2 - 1 Chelsea</body></html>",
    b"<html><body>Arsenal 2 - 1 Chelsea U21</body></html>",
    b"<html><body>Arsenal B 2 - 1 Chelsea</body></html>",
    b"<html><body>Arsenal 2 - 1 Chelsea Reserves</body></html>",
])
def test_result_matcher_rejects_squad_qualifier_mismatch(page):
    assert not MODULE.page_contains_result(page, "Arsenal", "Chelsea", "2-1")


def test_result_matcher_rejects_score_digit_substrings():
    assert not MODULE.page_contains_result(
        b"<html><body>Arsenal 12 - 1 Chelsea</body></html>",
        "Arsenal", "Chelsea", "2-1",
    )
    assert not MODULE.page_contains_result(
        b"<html><body>Arsenal 2 - 10 Chelsea</body></html>",
        "Arsenal", "Chelsea", "2-1",
    )


def test_result_matcher_accepts_punctuation_around_complete_fixture_tokens():
    page = b"<html><body><span>Arsenal</span> [2 - 1] <span>Chelsea</span></body></html>"
    assert MODULE.page_contains_result(page, "Arsenal", "Chelsea", "2-1")



def test_result_context_reads_official_json_ld_event_data():
    page = b"""<html><head>
    <script type="application/ld+json">
    {"@type":"SportsEvent","name":"Arsenal vs Chelsea",
     "homeTeam":{"name":"Arsenal"},"awayTeam":{"name":"Chelsea"},
     "result":"2-1"}
    </script></head><body>Match centre</body></html>"""
    assert MODULE.find_result_context(page, "Arsenal", "Chelsea", "2-1") is not None


def test_result_context_ignores_result_terms_in_executable_scripts():
    page = b"""<html><head>
    <script>const fake = "Arsenal Chelsea 2-1";</script>
    </head><body>Match centre</body></html>"""
    assert MODULE.find_result_context(page, "Arsenal", "Chelsea", "2-1") is None


def test_parser_version_tracks_structured_data_support():
    assert MODULE.PARSER_VERSION == "1.11.0"
