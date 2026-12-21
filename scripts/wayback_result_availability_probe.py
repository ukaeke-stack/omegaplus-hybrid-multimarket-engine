#!/usr/bin/env python3
"""Probe archived official match pages for conservative result-availability evidence."""
from __future__ import annotations
import argparse, csv, hashlib, html, json, re, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CDX_ENDPOINT = "https://web.archive.org/cdx/search/cdx"
USER_AGENT = "OMEGAPLUS-Research/1.0 (public archival evidence audit)"

def fetch_bytes(url: str, timeout: int = 30) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        return response.read()

def query_cdx(page_url: str, kickoff_utc: str) -> list[dict[str, str]]:
    kickoff = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    if kickoff.tzinfo is None:
        raise ValueError("kickoff_utc must include a timezone")
    params = [("url", page_url), ("output", "json"), ("filter", "statuscode:200"),
              ("filter", "mimetype:text/html"),
              ("from", kickoff.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")),
              ("fl", "timestamp,original,mimetype,statuscode,digest,length"),
              ("collapse", "digest"), ("limit", "100")]
    payload = json.loads(fetch_bytes(CDX_ENDPOINT + "?" + urlencode(params)).decode("utf-8"))
    if not payload:
        return []
    header, *rows = payload
    return [dict(zip(header, row)) for row in rows]

def page_contains_result(page: bytes, home_team: str, away_team: str, score: str) -> bool:
    text = html.unescape(re.sub(r"<[^>]+>", " ", page.decode("utf-8", errors="replace")))
    text = re.sub(r"\s+", " ", text).casefold()
    score = re.sub(r"\s+", "", score).casefold()
    score_pattern = re.escape(score).replace(r"\-", r"\s*[-:]\s*").replace(r"\:", r"\s*[-:]\s*")
    return home_team.casefold() in text and away_team.casefold() in text and re.search(score_pattern, text) is not None

def audit_manifest(manifest: Path, output_dir: Path, delay_seconds: float = 0.25) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    records = []
    with manifest.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            required = ("match_id", "kickoff_utc", "home_team", "away_team", "score", "official_result_url")
            missing = [field for field in required if not (row.get(field) or "").strip()]
            if missing:
                raise ValueError(f"Manifest row missing {missing}: {row}")
            captures = sorted(query_cdx(row["official_result_url"], row["kickoff_utc"]),
                              key=lambda item: item.get("timestamp", ""))
            evidence = None
            for capture in captures:
                timestamp = capture["timestamp"]
                snapshot_url = f'https://web.archive.org/web/{timestamp}id_/{capture["original"]}'
                try:
                    body = fetch_bytes(snapshot_url)
                except Exception as exc:
                    records.append({"match_id": row["match_id"], "capture_timestamp": timestamp,
                                    "snapshot_url": snapshot_url, "fetch_error": str(exc)})
                    time.sleep(delay_seconds)
                    continue
                if page_contains_result(body, row["home_team"], row["away_team"], row["score"]):
                    evidence = {
                        "match_id": row["match_id"], "kickoff_utc": row["kickoff_utc"],
                        "official_result_url": row["official_result_url"], "home_team": row["home_team"],
                        "away_team": row["away_team"], "expected_score": row["score"],
                        "earliest_observed_capture_utc": datetime.strptime(timestamp, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).isoformat(),
                        "capture_timestamp_is_exact_publication_time": False,
                        "availability_interpretation": "result content is evidenced no later than this archived capture",
                        "snapshot_url": snapshot_url, "cdx_digest": capture.get("digest"),
                        "content_sha256": hashlib.sha256(body).hexdigest(), "content_bytes": len(body)
                    }
                    break
                time.sleep(delay_seconds)
            records.append(evidence or {
                "match_id": row["match_id"], "kickoff_utc": row["kickoff_utc"],
                "official_result_url": row["official_result_url"], "capture_count": len(captures),
                "evidence_found": False,
                "interpretation": "no archived capture verified; absence is not proof that the result was unavailable"
            })
    report = {
        "method": "Wayback CDX capture index plus archived official-page content verification",
        "timestamp_semantics": "capture timestamp is a conservative upper bound, not first publication time",
        "records": records, "automated_candidate_pages": sum(bool(x.get("content_sha256")) for x in records),
        "manual_review_required": True, "manifest_rows": len(records), "strict_training_eligible_rows": 0,
        "training_note": "This pilot alone cannot prove exact first-publication time or historical feature availability."
    }
    (output_dir / "wayback_result_availability_audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("wayback_audit"))
    parser.add_argument("--delay-seconds", type=float, default=0.25)
    args = parser.parse_args()
    report = audit_manifest(args.manifest, args.output_dir, args.delay_seconds)
    print(json.dumps({k: v for k, v in report.items() if k != "records"}, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
