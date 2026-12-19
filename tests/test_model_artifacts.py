from datetime import datetime, timezone
import pytest
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, canonical_v2_sha256
from omegaplus_engine.data.verified_dataset import VerifiedDatasetSnapshot
from omegaplus_engine.data.persistent_snapshot import persist_verified_snapshot
from omegaplus_engine.models.artifacts import create_research_model_artifact, verify_research_model_artifact
from omegaplus_engine.models.verified_training import train_expected_goals_from_verified_artifact, train_decayed_poisson_or_dixon_coles_from_verified_artifact

def make_data(path):
    scores=((2,1),(1,0),(0,2),(3,1),(1,2),(2,2),(2,0),(0,1))
    rows=[]
    for i,(hg,ag) in enumerate(scores,1):
        k=datetime(2025,1,i,15,tzinfo=timezone.utc)
        rows.append(CanonicalMatchV2(match_id=f"m{i}",competition_id="l",competition_name="League",country="Test",season="2025",round=None,match_date=k.date(),kickoff_utc=k,date_precision="timestamp",home_team=f"H{i%3}",away_team=f"A{i%3}",home_goals=hg,away_goals=ag,source="licensed",retrieved_at_utc=datetime(2025,2,1,tzinfo=timezone.utc),upstream_source="Provider",upstream_source_url=f"https://example.test/{i}",upstream_licence="contract-v1"))
    s=VerifiedDatasetSnapshot(schema_version="verified-training-snapshot-v1",created_at_utc="2025-02-01T00:00:00Z",records=tuple(rows),record_count=len(rows),source_ids=("licensed",),content_sha256=canonical_v2_sha256(rows),reconciliation_reference_source="official",reconciliation_sources=("official","licensed"))
    persist_verified_snapshot(s,path,approval_references={"licensed":"approval-v1"})

def test_expected_goals_artifact_has_dataset_and_code_provenance(tmp_path):
    data=tmp_path/"data.json"; make_data(data)
    run=train_expected_goals_from_verified_artifact(data,fit_cutoff_utc=datetime(2025,3,1,tzinfo=timezone.utc),code_version="git:abc123")
    path=tmp_path/"model.json"; create_research_model_artifact(run,path)
    p=verify_research_model_artifact(path)
    assert p["training_provenance"]["code_version"]=="git:abc123"
    assert p["training_provenance"]["dataset_sha256"]==run.provenance.dataset_sha256
    assert p["deployment_authorized"] is False

def test_dixon_coles_parameters_are_preserved(tmp_path):
    data=tmp_path/"data.json"; make_data(data)
    run=train_decayed_poisson_or_dixon_coles_from_verified_artifact(data,fit_cutoff_utc=datetime(2025,3,1,tzinfo=timezone.utc),half_life_days=60,rho=-0.05,code_version="git:def456")
    path=tmp_path/"model.json"; create_research_model_artifact(run,path)
    p=verify_research_model_artifact(path)
    assert p["model"]["family"]=="dixon_coles_decay"
    assert p["model"]["parameters"]["rho"]==-0.05

def test_artifact_is_create_only(tmp_path):
    data=tmp_path/"data.json"; make_data(data)
    run=train_expected_goals_from_verified_artifact(data,fit_cutoff_utc=datetime(2025,3,1,tzinfo=timezone.utc),code_version="git:abc123")
    path=tmp_path/"model.json"; create_research_model_artifact(run,path)
    with pytest.raises(FileExistsError): create_research_model_artifact(run,path)

def test_tampering_is_detected(tmp_path):
    data=tmp_path/"data.json"; make_data(data)
    run=train_expected_goals_from_verified_artifact(data,fit_cutoff_utc=datetime(2025,3,1,tzinfo=timezone.utc),code_version="git:abc123")
    path=tmp_path/"model.json"; create_research_model_artifact(run,path)
    path.write_text(path.read_text().replace('"research_only"','"production"'),encoding="utf-8")
    with pytest.raises(ValueError,match="integrity"): verify_research_model_artifact(path)

def test_unversioned_code_cannot_be_persisted(tmp_path):
    data=tmp_path/"data.json"; make_data(data)
    run=train_expected_goals_from_verified_artifact(data,fit_cutoff_utc=datetime(2025,3,1,tzinfo=timezone.utc))
    with pytest.raises(ValueError,match="code_version"): create_research_model_artifact(run,tmp_path/"model.json")



def test_verifier_rejects_invalid_dataset_digest_even_with_recomputed_envelope(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["training_provenance"]["dataset_sha256"] = "not-a-digest"
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        verify_research_model_artifact(path)


def test_verifier_rejects_boolean_dataset_record_count_even_with_valid_hash(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["training_provenance"]["dataset_record_count"] = True
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="dataset record count"):
        verify_research_model_artifact(path)


def test_verifier_rejects_invalid_fit_cutoff_even_with_recomputed_envelope(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["training_provenance"]["fit_cutoff_utc"] = "not-a-timestamp"
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="valid ISO-8601"):
        verify_research_model_artifact(path)


def test_verifier_rejects_naive_fit_cutoff_even_with_recomputed_envelope(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["training_provenance"]["fit_cutoff_utc"] = "2025-03-01T00:00:00"
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="include a timezone"):
        verify_research_model_artifact(path)


def test_verifier_rejects_model_fit_cutoff_mismatch_even_with_recomputed_envelope(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["model"]["parameters"]["fit_cutoff_utc"] = "2025-03-02T00:00:00Z"
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="does not match training provenance"):
        verify_research_model_artifact(path)


def test_verifier_rejects_model_training_rows_above_dataset_count(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["model"]["parameters"]["training_rows"] = 999
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="exceeds verified dataset"):
        verify_research_model_artifact(path)


def test_verifier_rejects_source_approval_provenance_mismatch_even_with_recomputed_envelope(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["training_provenance"]["source_approval_references"] = [
        ["unapproved-source", "approval-v1"]
    ]
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="source approvals do not match"):
        verify_research_model_artifact(path)


def test_verifier_rejects_naive_dataset_creation_timestamp_even_with_recomputed_envelope(tmp_path):
    import hashlib
    import json
    from omegaplus_engine.models.artifacts import _canonical_bytes

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    path = tmp_path / "model.json"
    create_research_model_artifact(run, path)
    envelope = json.loads(path.read_text(encoding="utf-8"))
    envelope["payload"]["training_provenance"]["dataset_created_at_utc"] = "2025-02-01T00:00:00"
    envelope["artifact_sha256"] = hashlib.sha256(
        _canonical_bytes(envelope["payload"])
    ).hexdigest()
    path.write_bytes(_canonical_bytes(envelope))
    with pytest.raises(ValueError, match="must include a timezone"):
        verify_research_model_artifact(path)


def test_artifact_creation_rejects_boolean_dataset_record_count(tmp_path):
    from dataclasses import replace

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    invalid = replace(run, provenance=replace(run.provenance, dataset_record_count=True))
    with pytest.raises(ValueError, match="dataset record count"):
        create_research_model_artifact(invalid, tmp_path / "model.json")


def test_artifact_creation_rejects_mismatched_source_approvals(tmp_path):
    from dataclasses import replace

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    invalid = replace(
        run,
        provenance=replace(
            run.provenance,
            source_approval_references=(("different-source", "approval-v1"),),
        ),
    )
    with pytest.raises(ValueError, match="source approvals"):
        create_research_model_artifact(invalid, tmp_path / "model.json")


def test_artifact_creation_rejects_invalid_dataset_digest(tmp_path):
    from dataclasses import replace

    data = tmp_path / "data.json"
    make_data(data)
    run = train_expected_goals_from_verified_artifact(
        data, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=timezone.utc),
        code_version="git:abc123",
    )
    invalid = replace(
        run,
        provenance=replace(run.provenance, dataset_sha256="not-a-digest"),
    )
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        create_research_model_artifact(invalid, tmp_path / "model.json")
