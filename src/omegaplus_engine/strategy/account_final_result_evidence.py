"""Account settlement input bound to the signed canonical provider payload."""
from dataclasses import dataclass
from datetime import datetime, timezone
import base64
import hashlib
import json
from urllib.parse import urlsplit

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence import VerifiedResultPayload


@dataclass(frozen=True, slots=True)
class AccountAuthenticatedFinalResult:
    canonical_match_id: str
    competition: str
    home_team: str
    away_team: str
    kickoff_utc: datetime
    final_status: str
    match_record: MatchRecord
    provider_payload: VerifiedResultPayload

    def __post_init__(self):
        if (not isinstance(self.provider_payload, VerifiedResultPayload)
                or not self.provider_payload.has_valid_verification_seal()):
            raise PermissionError("provider payload must be issued by the configured cryptographic verifier")
        if not isinstance(self.match_record, MatchRecord):
            raise PermissionError("result must contain a normalized MatchRecord")
        for name, value in (("kickoff_utc", self.kickoff_utc),
                            ("record kickoff_utc", self.match_record.kickoff_utc)):
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise PermissionError(f"{name} must be timezone-aware")
        if self.kickoff_utc.astimezone(timezone.utc) != self.match_record.kickoff_utc.astimezone(timezone.utc):
            raise PermissionError("result kickoff instant mismatch")
        if self.final_status != "FT":
            raise PermissionError("only full-time results may be settled")
        if self.match_record.source != self.provider_payload.source_id:
            raise PermissionError("result source does not match verified provider identity")
        if self.match_record.match_id != self.canonical_match_id:
            raise PermissionError("result fixture identity mismatch")
        if (self.match_record.competition, self.match_record.home_team,
            self.match_record.away_team, self.match_record.kickoff_utc) != (
                self.competition, self.home_team, self.away_team, self.kickoff_utc
            ):
            raise PermissionError("result fixture metadata mismatch")

        # The signature authenticates bytes, not the caller's separate MatchRecord.
        # Accept the internal canonical envelope or one unambiguous API-Football
        # fixture response; bind every normalized field to the signed bytes.
        try:
            payload = json.loads(self.provider_payload.raw_body)
            if not isinstance(payload, dict):
                raise TypeError("payload must be an object")
            if payload.get("attestation_schema") == "omegaplus.api-football.capture.v1":
                if self.provider_payload.source_id != "api-football" or payload.get("source_id") != "api-football":
                    raise TypeError("capture attestation source identity mismatch")
                if payload.get("key_id") != self.provider_payload.key_id or payload.get("http_status") != 200:
                    raise TypeError("capture attestation key or HTTP status mismatch")
                correlation = payload.get("request_correlation_id")
                if not isinstance(correlation, str) or not correlation.strip():
                    raise TypeError("capture attestation correlation ID is missing")
                request_url = payload.get("request_url")
                parsed_url = urlsplit(request_url) if isinstance(request_url, str) else None
                if parsed_url is None or parsed_url.scheme != "https" or parsed_url.hostname != "v3.football.api-sports.io":
                    raise TypeError("capture attestation request URL is not the API-Football HTTPS endpoint")
                retrieved = datetime.fromisoformat(str(payload.get("retrieved_at_utc", "")).replace("Z", "+00:00"))
                if retrieved.tzinfo is None or retrieved.utcoffset() is None or retrieved.astimezone(timezone.utc) > self.provider_payload.verified_at_utc:
                    raise TypeError("capture attestation retrieval time is invalid")
                encoded_body = payload.get("response_body_base64")
                if not isinstance(encoded_body, str):
                    raise TypeError("capture attestation response bytes are missing")
                response_body = base64.b64decode(encoded_body, validate=True)
                response_digest = hashlib.sha256(response_body).hexdigest()
                if payload.get("response_sha256") != response_digest:
                    raise TypeError("capture attestation response digest mismatch")
                payload = json.loads(response_body)
                if not isinstance(payload, dict):
                    raise TypeError("attested provider response must be an object")
            if "response" in payload:
                if self.provider_payload.source_id != "api-football":
                    raise TypeError("API-Football payload must use the configured api-football source identity")
                response = payload["response"]
                errors = payload.get("errors", [])
                if not isinstance(response, list) or len(response) != 1 or errors not in ([], {}, None):
                    raise TypeError("provider response must contain exactly one clean fixture")
                item = response[0]
                if not isinstance(item, dict):
                    raise TypeError("provider fixture must be an object")
                fixture, league, teams, goals = (
                    item["fixture"], item["league"], item["teams"], item["goals"]
                )
                if not all(isinstance(part, dict) for part in (fixture, league, teams, goals)):
                    raise TypeError("provider fixture fields must be objects")
                fixture_id = fixture["id"]
                if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
                    raise TypeError("provider fixture ID is invalid")
                payload_match_id = f"api-football:{fixture_id}"
                status = fixture["status"]["short"]
                home_score, away_score = goals["home"], goals["away"]
                competition = league["name"]
                home_team = teams["home"]["name"]
                away_team = teams["away"]["name"]
                kickoff = datetime.fromisoformat(str(fixture["date"]).replace("Z", "+00:00"))
            else:
                fixture, score, status = payload["fixture"], payload["score"], payload["status"]
                if isinstance(fixture, str):
                    payload_match_id = fixture
                elif isinstance(fixture, dict):
                    payload_match_id = fixture["id"]
                else:
                    raise TypeError("fixture must be an identifier or object")
                if isinstance(score, dict):
                    home_score, away_score = score["home"], score["away"]
                elif isinstance(score, list) and len(score) == 2:
                    home_score, away_score = score
                else:
                    raise TypeError("score must contain exactly two goals")
                competition = payload["competition"]
                home_team = payload["home_team"]
                away_team = payload["away_team"]
                kickoff = datetime.fromisoformat(
                    str(payload["kickoff_utc"]).replace("Z", "+00:00")
                )
        except (TypeError, ValueError, KeyError, IndexError, AttributeError) as exc:
            raise PermissionError("signed provider payload does not match a supported final-result schema") from exc

        if (not isinstance(payload_match_id, str) or not payload_match_id.strip()
                or not isinstance(status, str) or status != "FT"
                or any(isinstance(goal, bool) or not isinstance(goal, int) or goal < 0
                       for goal in (home_score, away_score))
                or not isinstance(competition, str) or not isinstance(home_team, str)
                or not isinstance(away_team, str)
                or not isinstance(kickoff, datetime) or kickoff.tzinfo is None
                or kickoff.utcoffset() is None):
            raise PermissionError("signed provider payload contains invalid fixture, status, or score values")

        signed_fixture = (
            payload_match_id, competition, home_team, away_team,
            kickoff.astimezone(timezone.utc),
        )
        normalized_fixture = (
            self.canonical_match_id, self.competition, self.home_team, self.away_team,
            self.kickoff_utc.astimezone(timezone.utc),
        )
        if (signed_fixture != normalized_fixture or status != self.final_status
                or (home_score, away_score) != (
                    self.match_record.home_goals, self.match_record.away_goals
                )):
            raise PermissionError("normalized result does not match the signed provider payload")
