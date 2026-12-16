from datetime import datetime, timedelta, timezone
from omegaplus_engine.data.observation_store import MatchObservationStore
from omegaplus_engine.data.observation_reconciliation import detect_observation_conflicts

UTC = timezone.utc
T0 = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)

def test_only_approved_crosswalk_identities_are_compared(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store:
        a = store.append(source_id="a", entity_type="result", external_match_id="a-1", observed_at_utc=T0, idempotency_key="a1", payload={"status":"finished","home_goals":2,"away_goals":0})
        b = store.append(source_id="b", entity_type="result", external_match_id="b-1", observed_at_utc=T0, idempotency_key="b1", payload={"status":"finished","home_goals":1,"away_goals":0})
        findings = detect_observation_conflicts([a,b], approved_canonical_ids={("a","a-1"):"c-1",("b","b-1"):"c-1"})
        assert [(x.field,x.canonical_match_id) for x in findings] == [("home_goals","c-1")]

def test_unmapped_observations_are_ignored(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store:
        a = store.append(source_id="a",entity_type="fixture",external_match_id="a-1",observed_at_utc=T0,idempotency_key="a1",payload={"home_team":"Alpha"})
        b = store.append(source_id="b",entity_type="fixture",external_match_id="b-1",observed_at_utc=T0,idempotency_key="b1",payload={"home_team":"Beta"})
        assert detect_observation_conflicts([a,b],approved_canonical_ids={}) == ()

def test_latest_observation_per_provider_match_is_used(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store:
        old = store.append(source_id="a",entity_type="result",external_match_id="a-1",observed_at_utc=T0,idempotency_key="a1",payload={"home_goals":0})
        store.append(source_id="a",entity_type="result",external_match_id="a-1",observed_at_utc=T0+timedelta(minutes=5),idempotency_key="a2",payload={"home_goals":2})
        b = store.append(source_id="b",entity_type="result",external_match_id="b-1",observed_at_utc=T0,idempotency_key="b1",payload={"home_goals":2})
        history = store.history("a","result","a-1")
        assert detect_observation_conflicts([old,*history,b],approved_canonical_ids={("a","a-1"):"c-1",("b","b-1"):"c-1"}) == ()

def test_missing_fields_are_not_treated_as_disagreements(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store:
        a = store.append(source_id="a",entity_type="fixture",external_match_id="a-1",observed_at_utc=T0,idempotency_key="a1",payload={"home_team":"Alpha"})
        b = store.append(source_id="b",entity_type="fixture",external_match_id="b-1",observed_at_utc=T0,idempotency_key="b1",payload={"away_team":"Beta"})
        assert detect_observation_conflicts([a,b],approved_canonical_ids={("a","a-1"):"c-1",("b","b-1"):"c-1"}) == ()

def test_conflict_retains_source_and_observation_provenance(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store:
        a = store.append(source_id="a",entity_type="fixture",external_match_id="a-1",observed_at_utc=T0,idempotency_key="a1",payload={"kickoff_utc":"15:00Z"})
        b = store.append(source_id="b",entity_type="fixture",external_match_id="b-1",observed_at_utc=T0,idempotency_key="b1",payload={"kickoff_utc":"15:30Z"})
        findings = detect_observation_conflicts([a,b],approved_canonical_ids={("a","a-1"):"c-1",("b","b-1"):"c-1"})
        assert len(findings) == 1
        assert findings[0].field == "kickoff_utc"
        assert {v.source_id for v in findings[0].values} == {"a","b"}
        assert {v.observation_id for v in findings[0].values} == {a.observation_id,b.observation_id}
