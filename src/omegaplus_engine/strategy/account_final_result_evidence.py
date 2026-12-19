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
            fixture = payload["fixture"]
            score = payload["score"]
            status = payload["status"]
            payload_match_id = fixture if isinstance(fixture, str) else fixture["id"]
            if isinstance(score, dict):
                home_score, away_score = score["home"], score["away"]
            else:
                home_score, away_score = score
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            raise PermissionError("signed provider payload does not match the canonical result schema") from exc
        if (payload_match_id != self.canonical_match_id or status != self.final_status
                or (home_score, away_score) != (
                    self.match_record.home_goals, self.match_record.away_goals
                )):
            raise PermissionError("normalized result does not match the signed provider payload")
