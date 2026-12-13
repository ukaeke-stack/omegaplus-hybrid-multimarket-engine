import hashlib, hmac, json
from datetime import datetime, timedelta, timezone
import pytest
from omegaplus_engine.data.result_evidence import verify_signed_score_result
from omegaplus_engine.evaluation.score_settlement import MatchScoreResult

NOW=datetime(2026,12,13,19,tzinfo=timezone.utc)
SECRET=b"provider-test-secret-material-32-bytes-minimum!!"

def result(**changes):
    values=dict(match_id="fixture-77",full_time_home_goals=2,full_time_away_goals=1,
        first_half_home_goals=1,first_half_away_goals=0,settled_at_utc=NOW-timedelta(hours=1),
        settlement_source="provider-x",settlement_record_id="result-77")
    values.update(changes)
    return MatchScoreResult(**values)

def signed(parsed=None, **overrides):
    parsed=parsed or result()
    payload=dict(match_id=parsed.match_id,full_time_home_goals=parsed.full_time_home_goals,
        full_time_away_goals=parsed.full_time_away_goals,first_half_home_goals=parsed.first_half_home_goals,
        first_half_away_goals=parsed.first_half_away_goals,settled_at_utc=parsed.settled_at_utc.isoformat(),
        settlement_source=parsed.settlement_source,settlement_record_id=parsed.settlement_record_id)
    payload.update(overrides)
    raw=json.dumps(payload,separators=(",",":")).encode()
    return raw,"sha256="+hmac.new(SECRET,raw,hashlib.sha256).hexdigest()

def verify(parsed=None,raw=None,signature=None,**kwargs):
    parsed=parsed or result()
    if raw is None: raw,signature=signed(parsed)
    return verify_signed_score_result(result=parsed,raw_payload=raw,signature=signature,
        provider_id="provider-x",provider_record_id=parsed.settlement_record_id,
        provider_secret=SECRET,retrieved_at_utc=NOW-timedelta(minutes=2),now_utc=NOW,**kwargs)

def test_valid_signature_binds_exact_result_and_digest():
    raw,sig=signed()
    evidence=verify(raw=raw,signature=sig)
    assert evidence.payload_sha256==hashlib.sha256(raw).hexdigest()
    assert evidence.signature_algorithm=="hmac-sha256"

def test_rejects_tampering():
    raw,sig=signed()
    with pytest.raises(ValueError,match="HMAC signature"):
        verify(raw=raw.replace(b'"full_time_home_goals":2',b'"full_time_home_goals":3'),signature=sig)

def test_rejects_signed_payload_for_different_score():
    raw,sig=signed(full_time_home_goals=3)
    with pytest.raises(ValueError,match="does not match parsed result"):
        verify(raw=raw,signature=sig)

def test_rejects_duplicate_json_keys():
    raw=b'{"match_id":"fixture-77","match_id":"other"}'
    sig="sha256="+hmac.new(SECRET,raw,hashlib.sha256).hexdigest()
    with pytest.raises(ValueError,match="duplicate JSON field"): verify(raw=raw,signature=sig)

def test_rejects_extra_fields():
    raw,sig=signed(extra="unexpected")
    with pytest.raises(ValueError,match="exactly the required"): verify(raw=raw,signature=sig)

def test_rejects_provider_record_mismatch():
    raw,sig=signed()
    with pytest.raises(ValueError,match="record ID"):
        verify_signed_score_result(result=result(),raw_payload=raw,signature=sig,
            provider_id="provider-x",provider_record_id="wrong",provider_secret=SECRET,
            retrieved_at_utc=NOW,now_utc=NOW)

def test_rejects_short_secret_and_stale_evidence():
    raw,sig=signed()
    with pytest.raises(ValueError,match="at least 32 bytes"):
        verify_signed_score_result(result=result(),raw_payload=raw,signature=sig,
            provider_id="provider-x",provider_record_id="result-77",provider_secret=b"short",
            retrieved_at_utc=NOW,now_utc=NOW)
    with pytest.raises(ValueError,match="older than max_age"):
        verify_signed_score_result(result=result(),raw_payload=raw,signature=sig,
            provider_id="provider-x",provider_record_id="result-77",provider_secret=SECRET,
            retrieved_at_utc=NOW-timedelta(days=3),now_utc=NOW,max_age=timedelta(hours=12))

def test_rejects_future_retrieval_and_naive_clock():
    raw,sig=signed()
    with pytest.raises(ValueError,match="cannot be in the future"):
        verify_signed_score_result(result=result(),raw_payload=raw,signature=sig,
            provider_id="provider-x",provider_record_id="result-77",provider_secret=SECRET,
            retrieved_at_utc=NOW+timedelta(seconds=1),now_utc=NOW)
    with pytest.raises(ValueError,match="timezone-aware"):
        verify_signed_score_result(result=result(),raw_payload=raw,signature=sig,
            provider_id="provider-x",provider_record_id="result-77",provider_secret=SECRET,
            retrieved_at_utc=NOW,now_utc=datetime(2026,12,13,19))

def test_rejects_wrong_signature_prefix():
    raw,sig=signed()
    with pytest.raises(ValueError,match="sha256"):
        verify(raw=raw,signature="hmac="+sig[7:])
