"""Verify signed provider score payloads before result-ledger ingestion."""
from __future__ import annotations
import hashlib, hmac, json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from omegaplus_engine.evaluation.score_settlement import MatchScoreResult

_REQUIRED = {"match_id","full_time_home_goals","full_time_away_goals","first_half_home_goals","first_half_away_goals","settled_at_utc","settlement_source","settlement_record_id"}

@dataclass(frozen=True, slots=True)
class VerifiedResultEvidence:
    provider_id: str
    record_id: str
    payload_sha256: str
    signature_algorithm: str
    retrieved_at_utc: datetime
    verified_at_utc: datetime

    def __post_init__(self):
        for name in ("provider_id","record_id","payload_sha256"):
            value=getattr(self,name)
            if not isinstance(value,str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if len(self.payload_sha256)!=64 or any(c not in "0123456789abcdef" for c in self.payload_sha256):
            raise ValueError("payload_sha256 must be lowercase SHA-256 hex")
        if self.signature_algorithm!="hmac-sha256":
            raise ValueError("unsupported signature algorithm")
        for name in ("retrieved_at_utc","verified_at_utc"):
            value=getattr(self,name)
            if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")

def _unique_object(pairs: list[tuple[str,Any]]) -> dict[str,Any]:
    result={}
    for key,value in pairs:
        if key in result: raise ValueError(f"duplicate JSON field: {key}")
        result[key]=value
    return result

def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)

def verify_signed_score_result(*, result: MatchScoreResult, raw_payload: bytes,
    signature: str, provider_id: str, provider_record_id: str, provider_secret: bytes,
    retrieved_at_utc: datetime, now_utc: datetime|None=None,
    max_age: timedelta=timedelta(hours=24)) -> VerifiedResultEvidence:
    """Authenticate raw provider JSON and bind it to one parsed score result.

    Signature format: sha256=<lowercase hex HMAC-SHA256>. Keys are runtime-only.
    """
    if not isinstance(result,MatchScoreResult): raise TypeError("result must be MatchScoreResult")
    if not isinstance(raw_payload,bytes) or not raw_payload: raise ValueError("raw_payload must be non-empty bytes")
    if not isinstance(provider_secret,bytes) or len(provider_secret)<32:
        raise ValueError("provider_secret must contain at least 32 bytes")
    for name,value in (("provider_id",provider_id),("provider_record_id",provider_record_id)):
        if not isinstance(value,str) or not value.strip(): raise ValueError(f"{name} must be non-empty")
    if provider_record_id!=result.settlement_record_id: raise ValueError("provider record ID does not match parsed result")
    if not isinstance(max_age,timedelta) or max_age<=timedelta(0): raise ValueError("max_age must be positive")
    retrieved=_utc(retrieved_at_utc,"retrieved_at_utc")
    now=_utc(now_utc or datetime.now(timezone.utc),"now_utc")
    if retrieved>now: raise ValueError("retrieved_at_utc cannot be in the future")
    if now-retrieved>max_age: raise ValueError("provider evidence is older than max_age")
    if not isinstance(signature,str) or not signature.startswith("sha256="):
        raise ValueError("signature must use sha256=<hex> format")
    supplied=signature[7:]
    expected=hmac.new(provider_secret,raw_payload,hashlib.sha256).hexdigest()
    if len(supplied)!=64 or not hmac.compare_digest(supplied,expected):
        raise ValueError("provider HMAC signature verification failed")
    try: payload=json.loads(raw_payload.decode("utf-8"),object_pairs_hook=_unique_object)
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:
        raise ValueError("provider payload must be valid UTF-8 JSON") from exc
    if not isinstance(payload,dict) or set(payload)!=_REQUIRED:
        raise ValueError("provider payload must contain exactly the required score-result fields")
    expected_fields={
        "match_id":result.match_id,
        "full_time_home_goals":result.full_time_home_goals,
        "full_time_away_goals":result.full_time_away_goals,
        "first_half_home_goals":result.first_half_home_goals,
        "first_half_away_goals":result.first_half_away_goals,
        "settlement_source":result.settlement_source,
        "settlement_record_id":result.settlement_record_id,
    }
    for field,expected_value in expected_fields.items():
        actual=payload[field]
        if isinstance(expected_value,int) and (isinstance(actual,bool) or not isinstance(actual,int)):
            raise ValueError(f"provider payload field {field} has invalid type")
        if actual!=expected_value: raise ValueError(f"provider payload field {field} does not match parsed result")
    try: payload_time=datetime.fromisoformat(str(payload["settled_at_utc"]).replace("Z","+00:00"))
    except ValueError as exc: raise ValueError("payload settled_at_utc must be ISO-8601") from exc
    if _utc(payload_time,"payload.settled_at_utc")!=_utc(result.settled_at_utc,"result.settled_at_utc"):
        raise ValueError("provider payload settled_at_utc does not match parsed result")
    return VerifiedResultEvidence(provider_id,provider_record_id,
        hashlib.sha256(raw_payload).hexdigest(),"hmac-sha256",retrieved,now)
