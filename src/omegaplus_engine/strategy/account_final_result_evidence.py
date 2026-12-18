"""Account-bound wrapper for authenticated full-time result evidence."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence import VerifiedResultEvidence


@dataclass(frozen=True, slots=True)
class AccountAuthenticatedFinalResult:
    canonical_match_id: str
    competition: str
    home_team: str
    away_team: str
    kickoff_utc: datetime
    final_status: str
    match_record: MatchRecord
    provider_payload: VerifiedResultEvidence

    def __post_init__(self) -> None:
        if not all(isinstance(v, str) and v.strip() for v in (
            self.canonical_match_id, self.competition, self.home_team, self.away_team
        )):
            raise ValueError("canonical fixture identity fields must be non-empty")
        if self.final_status != "FT":
            raise PermissionError("only an explicit full-time result can be settled")
        if not isinstance(self.kickoff_utc, datetime) or self.kickoff_utc.tzinfo is None:
            raise ValueError("kickoff_utc must be timezone-aware")
        if not isinstance(self.match_record, MatchRecord):
            raise ValueError("match_record must be a MatchRecord")
        if not isinstance(self.provider_payload, VerifiedResultEvidence) or self.provider_payload.verification != "verified":
            raise PermissionError("result payload must carry verified authentication evidence")
        record = self.match_record
        identity = (self.canonical_match_id, self.competition, self.home_team, self.away_team)
        observed = (record.match_id, record.competition, record.home_team, record.away_team)
        if identity != observed or self.kickoff_utc.astimezone(timezone.utc) != record.kickoff_utc.astimezone(timezone.utc):
            raise PermissionError("authenticated result does not match canonical fixture identity")
        payload = self.provider_payload.payload
        if not isinstance(payload, dict) or payload.get("fixture") != self.canonical_match_id or payload.get("status") != "FT":
            raise PermissionError("authenticated payload does not identify this full-time fixture")
        score = payload.get("score")
        if not isinstance(score, (list, tuple)) or len(score) != 2 or tuple(score) != (record.home_goals, record.away_goals):
            raise PermissionError("authenticated payload score does not match canonical result")
        if self.provider_payload.source_id != record.source:
            raise PermissionError("authenticated source identity does not match result record")
