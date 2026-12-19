"""Account settlement input bound to the signed canonical provider payload."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json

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
        if not isinstance(self.provider_payload, VerifiedResultPayload):
            raise PermissionError("provider payload must be cryptographically verified")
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

        # The HMAC authenticates bytes, not the caller's separate MatchRecord.
        # Require a canonical signed payload contract so those values cannot diverge.
        try:
            payload = json.loads(self.provider_payload.raw_body)
            if not isinstance(payload, dict):
                raise TypeError("payload must be an object")
            fixture = payload["fixture"]
            score = payload["score"]
            status = payload["status"]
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
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            raise PermissionError("signed provider payload does not match the canonical result schema") from exc
        if (not isinstance(payload_match_id, str) or not payload_match_id.strip()
                or not isinstance(status, str) or status != "FT"
                or any(isinstance(goal, bool) or not isinstance(goal, int) or goal < 0
                       for goal in (home_score, away_score))):
            raise PermissionError("signed provider payload contains invalid fixture, status, or score values")
        if (payload_match_id != self.canonical_match_id or status != self.final_status
                or (home_score, away_score) != (
                    self.match_record.home_goals, self.match_record.away_goals
                )):
            raise PermissionError("normalized result does not match the signed provider payload")
