#!/usr/bin/env python3
"""Probe archived official match pages for conservative result-availability evidence.

A Wayback capture is evidence that content was observable no later than the
capture timestamp. It is never treated as the original publication timestamp.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

CDX_ENDPOINT = "https://web.archive.org/cdx/search/cdx"
USER_AGENT = "OMEGAPLUS-Research/1.1 (public archival evidence audit)"
PARSER_VERSION = "1.11.0"
CDX_CAPTURE_PAGE_SIZE = 100
CDX_MAX_PAGES = 100
MAX_RESPONSE_BYTES = 20 * 1024 * 1024


def fetch_bytes(
    url: str, timeout: int = 20, attempts: int = 3,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> bytes:
    """Fetch with bounded retries and a hard response-size ceiling."""
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 1:
        raise ValueError("attempts must be at least one")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer")
    request = Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(attempts):
        try:
            with urlopen(request, timeout=timeout) as response:
                body = response.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise ValueError(f"response exceeds maximum size of {max_bytes} bytes")
                return body
        except HTTPError as exc:
            if exc.code not in {408, 425, 429, 500, 502, 503, 504} or attempt + 1 == attempts:
                raise
        except (URLError, TimeoutError, OSError):
            if attempt + 1 == attempts:
                raise
        time.sleep(0.5 * (2 ** attempt))
    raise RuntimeError("network retry loop exhausted unexpectedly")


def parse_aware_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("kickoff_utc must include an explicit timezone offset")
    return parsed.astimezone(timezone.utc)


def query_cdx(page_url: str, kickoff_utc: str) -> list[dict[str, str]]:
    """Retrieve CDX captures with resume-key pagination and explicit safety bounds."""
    kickoff = parse_aware_utc(kickoff_utc)
    base_params = [
        ("url", page_url), ("output", "json"),
        ("filter", "statuscode:200"), ("filter", "mimetype:text/html"),
        ("from", kickoff.strftime("%Y%m%d%H%M%S")),
        # urlkey is required for correct CDX resume-key behavior.
        ("fl", "urlkey,timestamp,original,mimetype,statuscode,digest,length"),
        ("collapse", "digest"), ("limit", str(CDX_CAPTURE_PAGE_SIZE)),
        ("showResumeKey", "true"),
    ]
    all_rows: list[dict[str, str]] = []
    seen_resume_keys: set[str] = set()
    pages = 0
    truncated = False
    resume_key = None
    while pages < CDX_MAX_PAGES:
        params = list(base_params)
        if resume_key:
            params.append(("resumeKey", resume_key))
        payload = json.loads(fetch_bytes(CDX_ENDPOINT + "?" + urlencode(params)).decode("utf-8"))
        if not isinstance(payload, list):
            raise ValueError("Unexpected CDX JSON response: expected a list")
        if not payload:
            break
        header = payload[0]
        required_fields = {
            "urlkey", "timestamp", "original", "mimetype",
            "statuscode", "digest", "length",
        }
        if (
            not isinstance(header, list)
            or not header
            or not all(isinstance(field, str) and field for field in header)
            or len(header) != len(set(header))
            or not required_fields.issubset(header)
        ):
            raise ValueError("Unexpected CDX JSON response header")
        next_key = None
        for item in payload[1:]:
            if not isinstance(item, list):
                raise ValueError("Unexpected CDX JSON response row: expected a list")
            if not item:
                continue
            if len(item) == 1 and isinstance(item[0], str):
                if next_key is not None:
                    raise ValueError("Unexpected CDX JSON response: multiple resume keys")
                next_key = item[0]
                continue
            if len(item) != len(header):
                raise ValueError("Unexpected CDX JSON response row: field count mismatch")
            if not all(isinstance(value, str) for value in item):
                raise ValueError("Unexpected CDX JSON response row: fields must be strings")
            row = dict(zip(header, item))
            if not re.fullmatch(r"\d{14}", row.get("timestamp", "")):
                raise ValueError("Unexpected CDX JSON response row: invalid capture timestamp")
            if not row.get("original"):
                raise ValueError("Unexpected CDX JSON response row: missing original URL")
            all_rows.append(row)
        pages += 1
        if not next_key:
            break
        if next_key in seen_resume_keys:
            raise RuntimeError("CDX resume key repeated; refusing pagination loop")
        seen_resume_keys.add(next_key)
        resume_key = next_key
    else:
        truncated = bool(resume_key)
    all_rows.append({
        "_cdx_metadata": True,
        "pages_fetched": str(pages),
        "page_size": str(CDX_CAPTURE_PAGE_SIZE),
        "page_limit_reached": str(truncated).lower(),
        "resume_key_used": str(bool(seen_resume_keys)).lower(),
    })
    return all_rows

def _normalise_text(value: str) -> str:
    value = html.unescape(value).casefold()
    return re.sub(r"\s+", " ", value).strip()


def find_result_context(
    page: bytes, home_team: str, away_team: str, score: str, *, max_span: int = 600
) -> str | None:
    """Return a short visible-text window containing both teams and the score."""
    decoded = page.decode("utf-8", errors="replace")
    # Some official match pages expose structured event/result data in JSON-LD
    # rather than ordinary rendered text. Preserve only explicitly typed JSON
    # data blocks; discard executable scripts and styles.
    structured_data = re.findall(
        r"<script\b(?=[^>]*\btype\s*=\s*[\"']application/(?:ld\+json|json)[\"'])"
        r"[^>]*>(.*?)</script\s*>",
        decoded,
        flags=re.IGNORECASE | re.DOTALL,
    )
    decoded = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", " ", decoded,
                     flags=re.IGNORECASE | re.DOTALL)
    visible_text = re.sub(r"<[^>]+>", " ", decoded + " " + " ".join(structured_data))
    visible_text = _normalise_text(visible_text)
    home = _normalise_text(home_team)
    away = _normalise_text(away_team)
    compact_score = re.sub(r"\s+", "", score).casefold()
    score_pattern = re.escape(compact_score).replace(r"\-", r"\s*[-:]\s*").replace(
        r"\:", r"\s*[-:]\s*"
    )
    if not home or not away:
        return None
    # Require whole-token team names and reject common squad qualifiers.
    # "Arsenal" is a whole token in "Arsenal Women", but that is a different fixture.
    squad_qualifier = r"(?:women(?:'s)?|ladies|girls|u(?:17|18|19|21|23)|reserves?|academy|youth|ii|b)\b"
    home_pattern = (
        r"(?<![\w])" + re.escape(home) + r"(?![\w])(?!\s+" + squad_qualifier + r")"
    )
    away_pattern = (
        r"(?<![\w])" + re.escape(away) + r"(?![\w])(?!\s+" + squad_qualifier + r")"
    )
    home_positions = [match.start() for match in re.finditer(home_pattern, visible_text)]
    away_positions = [match.start() for match in re.finditer(away_pattern, visible_text)]
    # Scores must be complete numeric tokens; a 2-1 target must not match
    # inside 12-1, 2-10, or an unrelated longer number.
    score_matches = list(re.finditer(r"(?<!\d)(?:" + score_pattern + r")(?!\d)", visible_text))
    candidates = []
    for home_pos in home_positions:
        for away_pos in away_positions:
            for score_match in score_matches:
                left = min(home_pos, away_pos, score_match.start())
                right = max(
                    home_pos + len(home), away_pos + len(away), score_match.end()
                )
                if right - left <= max_span:
                    candidates.append((left, right))
    if not candidates:
        return None
    left, right = min(candidates, key=lambda span: span[1] - span[0])
    snippet = visible_text[max(0, left - 100):min(len(visible_text), right + 100)]
    return snippet[:400]

def page_contains_result(page: bytes, home_team: str, away_team: str, score: str) -> bool:
    return find_result_context(page, home_team, away_team, score) is not None

def load_manifest_rows(manifest: Path) -> list[dict[str, str]]:
    """Validate the complete manifest before making any archive requests."""
    required = ("match_id", "kickoff_utc", "home_team", "away_team", "score", "official_result_url")
    with manifest.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Manifest must have a unique, non-empty CSV header")
        missing_columns = [field for field in required if field not in reader.fieldnames]
        if missing_columns:
            raise ValueError(f"Manifest missing required columns: {missing_columns}")
        rows = list(reader)
    if not rows:
        raise ValueError("Manifest contains no match rows")
    seen_ids: set[str] = set()
    validated = []
    for line_number, row in enumerate(rows, start=2):
        missing = [field for field in required if not (row.get(field) or "").strip()]
        if missing:
            raise ValueError(f"Manifest row {line_number} missing required values: {missing}")
        match_id = row["match_id"].strip()
        if match_id in seen_ids:
            raise ValueError(f"Manifest row {line_number} duplicates match_id {match_id!r}")
        seen_ids.add(match_id)
        parse_aware_utc(row["kickoff_utc"].strip())
        if re.fullmatch(r"\d+\s*[-:]\s*\d+", row["score"].strip()) is None:
            raise ValueError(f"Manifest row {line_number} has invalid full-time score")
        parsed_url = urlparse(row["official_result_url"].strip())
        if parsed_url.scheme != "https" or not parsed_url.netloc or parsed_url.username or parsed_url.password:
            raise ValueError(f"Manifest row {line_number} requires an absolute HTTPS result URL")
        validated.append({key: value.strip() if isinstance(value, str) else value for key, value in row.items()})
    return validated


def audit_manifest(manifest: Path, output_dir: Path, delay_seconds: float = 0.25) -> dict:
    if isinstance(delay_seconds, bool) or not isinstance(delay_seconds, (int, float)) or not math.isfinite(delay_seconds) or delay_seconds < 0:
        raise ValueError("delay_seconds must be a finite non-negative number")
    rows = load_manifest_rows(manifest)
    output_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for row in rows:
        kickoff = parse_aware_utc(row["kickoff_utc"])
        cdx_error = None
        cdx_meta = {}
        try:
            queried = query_cdx(row["official_result_url"], row["kickoff_utc"])
            cdx_meta = next((item for item in queried if item.get("_cdx_metadata")), {})
            captures = sorted(
                [item for item in queried if not item.get("_cdx_metadata")],
                key=lambda item: item.get("timestamp", ""),
            )
        except Exception as exc:
            captures = []
            cdx_error = f"{type(exc).__name__}: {exc}"
        capture_audits = []
        matching_evidence = []
        for capture in captures:
            timestamp = capture.get("timestamp", "")
            original = capture.get("original") or row["official_result_url"]
            snapshot_url = f"https://web.archive.org/web/{timestamp}id_/{original}"
            audit = {
                "capture_timestamp": timestamp,
                "capture_at_utc": None,
                "snapshot_url": snapshot_url,
                "cdx_digest": capture.get("digest"),
                "cdx_length": capture.get("length"),
                "fetch_status": "not_attempted",
            }
            try:
                capture_dt = datetime.strptime(timestamp, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                audit["capture_at_utc"] = capture_dt.isoformat()
                if capture_dt < kickoff:
                    audit["fetch_status"] = "rejected_pre_kickoff"
                    capture_audits.append(audit)
                    continue
                body = fetch_bytes(snapshot_url)
                audit["fetch_status"] = "fetched"
                audit["content_bytes"] = len(body)
                audit["content_sha256"] = hashlib.sha256(body).hexdigest()
                audit["result_context"] = find_result_context(
                    body, row["home_team"], row["away_team"], row["score"]
                )
                audit["matches_expected_teams_and_score"] = audit["result_context"] is not None
                if audit["matches_expected_teams_and_score"]:
                    matching_evidence.append(audit)
            except Exception as exc:
                audit["fetch_status"] = "fetch_error"
                audit["fetch_error"] = f"{type(exc).__name__}: {exc}"
            capture_audits.append(audit)
            if delay_seconds:
                time.sleep(delay_seconds)

        earliest = matching_evidence[0] if matching_evidence else None
        record = {
            "match_id": row["match_id"],
            "kickoff_utc": kickoff.isoformat(),
            "official_result_url": row["official_result_url"],
            "home_team": row["home_team"],
            "away_team": row["away_team"],
            "expected_score": row["score"],
            "capture_count": len(captures),
            "cdx_pages_fetched": int(cdx_meta.get("pages_fetched", "1" if captures else "0")),
            "cdx_page_size": int(cdx_meta.get("page_size", str(CDX_CAPTURE_PAGE_SIZE))),
            "cdx_page_limit_reached": cdx_meta.get("page_limit_reached", "false") == "true",
            "cdx_resume_key_used": cdx_meta.get("resume_key_used", "false") == "true",
            "captures_examined": len(capture_audits),
            "cdx_query_error": cdx_error,
            "matching_capture_count": len(matching_evidence),
            "evidence_found": bool(earliest),
            "capture_audit": capture_audits,
            "parser_version": PARSER_VERSION,
        }
        if earliest:
            record.update({
                "earliest_observed_capture_utc": earliest["capture_at_utc"],
                "capture_timestamp_is_exact_publication_time": False,
                "availability_interpretation": (
                    "the expected teams and score were present in the archived page; "
                    "result content is evidenced no later than this capture"
                ),
                "snapshot_url": earliest["snapshot_url"],
                "cdx_digest": earliest["cdx_digest"],
                "content_sha256": earliest["content_sha256"],
                "content_bytes": earliest["content_bytes"],
            })
        else:
            record["interpretation"] = (
                "no archived capture verified; absence is not proof that the result was unavailable"
            )
        records.append(record)

    report = {
        "method": "Wayback CDX capture index plus archived official-page content verification",
        "parser_version": PARSER_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "timestamp_semantics": "capture timestamp is a conservative upper bound, not first publication time",
        "records": records,
        "manifest_rows": len(records),
        "captures_returned": sum(item["capture_count"] for item in records),
        "captures_examined": sum(item["captures_examined"] for item in records),
        "records_at_cdx_page_limit": sum(item["cdx_page_limit_reached"] for item in records),
        "cdx_pagination_semantics": (
            "CDX resume-key pagination uses 100-row pages and a 100-page safety cap. "
            "Rows reaching that cap are flagged as potentially incomplete."
        ),
        "matching_capture_pages": sum(item["evidence_found"] for item in records),
        "cdx_query_errors": sum(item["cdx_query_error"] is not None for item in records),
        "fetch_errors": sum(
            capture["fetch_status"] == "fetch_error"
            for item in records for capture in item["capture_audit"]
        ),
        "manual_review_required": True,
        "strict_training_eligible_rows": 0,
        "training_note": (
            "This probe identifies manual-review candidates only. It cannot prove exact first-publication "
            "time, feature availability, or strict historical training eligibility."
        ),
    }
    (output_dir / "wayback_result_availability_audit.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    queue_fields = (
        "match_id", "kickoff_utc", "home_team", "away_team", "expected_score",
        "official_result_url", "retrieved_at_utc", "evidence_class", "availability_bound_at_utc",
        "snapshot_url", "capture_timestamp", "cdx_digest", "content_sha256",
        "content_bytes", "result_context", "parser_version", "review_status",
        "reviewer_id", "reviewed_at_utc", "review_note",
    )
    with (output_dir / "availability_evidence_review_queue.csv").open(
        "w", newline="", encoding="utf-8"
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=queue_fields)
        writer.writeheader()
        for item in records:
            candidates = sorted(
                (capture for capture in item["capture_audit"]
                 if capture.get("matches_expected_teams_and_score")),
                key=lambda capture: capture.get("capture_timestamp", ""),
            )
            selected = candidates[0] if candidates else None
            writer.writerow({
                "match_id": item["match_id"],
                "kickoff_utc": item["kickoff_utc"],
                "home_team": item["home_team"],
                "away_team": item["away_team"],
                "expected_score": item["expected_score"],
                "official_result_url": item["official_result_url"],
                "retrieved_at_utc": report["generated_at_utc"],
                "evidence_class": "ARCHIVE_CAPTURE_UPPER_BOUND" if selected else "",
                "availability_bound_at_utc": selected.get("capture_at_utc", "") if selected else "",
                "snapshot_url": selected.get("snapshot_url", "") if selected else "",
                "capture_timestamp": selected.get("capture_timestamp", "") if selected else "",
                "cdx_digest": selected.get("cdx_digest", "") if selected else "",
                "content_sha256": selected.get("content_sha256", "") if selected else "",
                "content_bytes": selected.get("content_bytes", "") if selected else "",
                "result_context": selected.get("result_context", "") if selected else "",
                "parser_version": PARSER_VERSION,
                "review_status": "pending" if selected else "no_candidate",
                "reviewer_id": "",
                "reviewed_at_utc": "",
                "review_note": (
                    "Automated candidate only; manually inspect archived page and fixture identity."
                    if selected else
                    "No verified capture; absence is not proof of non-availability."
                ),
            })
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("wayback_audit"))
    parser.add_argument("--delay-seconds", type=float, default=0.25)
    args = parser.parse_args()
    report = audit_manifest(args.manifest, args.output_dir, args.delay_seconds)
    print(json.dumps({key: value for key, value in report.items() if key != "records"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
