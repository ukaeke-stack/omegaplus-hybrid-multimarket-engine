from datetime import datetime, timezone, timedelta

import pytest

from omegaplus_engine.data.provider_authorization import ProviderAuthorization


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
END = datetime(2027, 1, 1, tzinfo=UTC)


def authorization(**overrides):
    values = {
        "source_name": "ExampleProvider",
        "approval_reference": "LEGAL-APPROVAL-42",
        "rights_review_reference": "RIGHTS-REVIEW-19",
        "terms_version": "2026-10",
        "effective_from_utc": START,
        "effective_until_utc": END,
        "approved_competitions": frozenset({"ENG-PREMIER-LEAGUE"}),
        "permitted_purposes": frozenset({"collection", "retention", "model_training"}),
        "reviewer_id": "reviewer-1",
        "reviewed_at_utc": START - timedelta(days=1),
    }
    values.update(overrides)
    return ProviderAuthorization(**values)


def test_authorizes_exact_source_competition_purpose_and_time():
    authorization().authorize(
        source_name="ExampleProvider",
        competition="ENG-PREMIER-LEAGUE",
        purpose="model_training",
        at_utc=START,
    )


@pytest.mark.parametrize("field,value", [
    ("source_name", "OtherProvider"),
    ("competition", "NPFL"),
    ("purpose", "product_display"),
])
def test_rejects_scope_mismatch(field, value):
    args = {
        "source_name": "ExampleProvider",
        "competition": "ENG-PREMIER-LEAGUE",
        "purpose": "collection",
        "at_utc": START,
    }
    args[field] = value
    with pytest.raises(PermissionError):
        authorization().authorize(**args)


@pytest.mark.parametrize("at", [
    START - timedelta(microseconds=1),
    END,
])
def test_rejects_outside_effective_window(at):
    with pytest.raises(PermissionError):
        authorization().authorize(
            source_name="ExampleProvider",
            competition="ENG-PREMIER-LEAGUE",
            purpose="collection",
            at_utc=at,
        )


@pytest.mark.parametrize("field", [
    "source_name", "approval_reference", "rights_review_reference",
    "terms_version", "reviewer_id",
])
def test_rejects_missing_review_provenance(field):
    with pytest.raises(ValueError):
        authorization(**{field: " "})


def test_rejects_naive_authorization_timestamps():
    with pytest.raises(ValueError):
        authorization(effective_from_utc=datetime(2026, 1, 1))


def test_rejects_invalid_effective_window():
    with pytest.raises(ValueError):
        authorization(effective_until_utc=START)


def test_rejects_review_after_effective_start():
    with pytest.raises(ValueError):
        authorization(reviewed_at_utc=START + timedelta(seconds=1))


def test_rejects_empty_competition_scope():
    with pytest.raises(ValueError):
        authorization(approved_competitions=frozenset())


def test_rejects_empty_purpose_scope():
    with pytest.raises(ValueError):
        authorization(permitted_purposes=frozenset())


def test_rejects_unknown_purpose_at_construction():
    with pytest.raises(ValueError):
        authorization(permitted_purposes=frozenset({"collection", "everything"}))


def test_rejects_naive_authorization_check_time():
    with pytest.raises(ValueError):
        authorization().authorize(
            source_name="ExampleProvider",
            competition="ENG-PREMIER-LEAGUE",
            purpose="collection",
            at_utc=datetime(2026, 6, 1),
        )


def test_explicit_wildcard_scope_authorizes_provider_wide_request():
    authorization(approved_competitions=frozenset({"*"})).authorize(
        source_name="ExampleProvider",
        competition="NPFL",
        purpose="collection",
        at_utc=START,
    )


def test_competition_scope_is_not_implicitly_wildcarded():
    with pytest.raises(PermissionError):
        authorization().authorize(
            source_name="ExampleProvider",
            competition="*",
            purpose="collection",
            at_utc=START,
        )


def test_load_provider_authorization_from_reviewed_json_file(tmp_path):
    import json
    from omegaplus_engine.data.provider_authorization import load_provider_authorization

    path = tmp_path / "rights.json"
    path.write_text(json.dumps({
        "source_name": "ExampleProvider",
        "approval_reference": "APPROVAL-1",
        "rights_review_reference": "REVIEW-1",
        "terms_version": "2026-10",
        "effective_from_utc": "2026-01-01T00:00:00Z",
        "effective_until_utc": "2027-01-01T00:00:00Z",
        "approved_competitions": ["NPFL"],
        "permitted_purposes": ["collection", "retention"],
        "reviewer_id": "reviewer-1",
        "reviewed_at_utc": "2025-12-31T00:00:00Z",
    }), encoding="utf-8")

    loaded = load_provider_authorization(path, expected_source_name="ExampleProvider")
    assert loaded.approved_competitions == frozenset({"NPFL"})
    loaded.authorize(
        source_name="ExampleProvider", competition="NPFL",
        purpose="collection", at_utc=START,
    )


def test_loader_rejects_wrong_provider_and_unexpected_fields(tmp_path):
    import json
    from omegaplus_engine.data.provider_authorization import load_provider_authorization

    path = tmp_path / "rights.json"
    data = {
        "source_name": "OtherProvider",
        "approval_reference": "APPROVAL-1",
        "rights_review_reference": "REVIEW-1",
        "terms_version": "2026-10",
        "effective_from_utc": "2026-01-01T00:00:00Z",
        "effective_until_utc": "2027-01-01T00:00:00Z",
        "approved_competitions": ["NPFL"],
        "permitted_purposes": ["collection"],
        "reviewer_id": "reviewer-1",
        "reviewed_at_utc": "2025-12-31T00:00:00Z",
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="different provider"):
        load_provider_authorization(path, expected_source_name="ExampleProvider")

    data["source_name"] = "ExampleProvider"
    data["unexpected"] = "not-allowed"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected fields"):
        load_provider_authorization(path, expected_source_name="ExampleProvider")


def test_loader_rejects_invalid_json_and_malformed_timestamp(tmp_path):
    from omegaplus_engine.data.provider_authorization import load_provider_authorization

    path = tmp_path / "rights.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="valid JSON"):
        load_provider_authorization(path, expected_source_name="ExampleProvider")


def test_authorization_fingerprint_is_stable_and_covers_reviewed_scope():
    first = authorization()
    equivalent = authorization()
    changed_terms = authorization(terms_version="2026-11")
    assert first.authorization_fingerprint == equivalent.authorization_fingerprint
    assert first.authorization_fingerprint.startswith("sha256:")
    assert first.authorization_fingerprint != changed_terms.authorization_fingerprint


def test_competition_scopes_are_trimmed_before_authorization():
    scoped = authorization(approved_competitions=frozenset({" ENG-PREMIER-LEAGUE "}))
    scoped.authorize(
        source_name=" ExampleProvider ",
        competition=" ENG-PREMIER-LEAGUE ",
        purpose="collection",
        at_utc=START,
    )
    assert scoped.approved_competitions == frozenset({"ENG-PREMIER-LEAGUE"})


def test_rejects_duplicate_competitions_after_normalization():
    with pytest.raises(ValueError, match="duplicate normalized"):
        authorization(approved_competitions=frozenset({"NPFL", " NPFL "}))


@pytest.mark.parametrize("source,competition", [
    ("", "ENG-PREMIER-LEAGUE"),
    ("ExampleProvider", ""),
    ("ExampleProvider", "   "),
])
def test_authorize_rejects_blank_request_scope(source, competition):
    with pytest.raises(PermissionError):
        authorization().authorize(
            source_name=source,
            competition=competition,
            purpose="collection",
            at_utc=START,
        )


@pytest.mark.parametrize("purpose", [None, "", "MODEL_TRAINING", [], {}, True])
def test_authorize_rejects_malformed_purpose_values(purpose):
    with pytest.raises(PermissionError, match="supported purpose"):
        authorization().authorize(
            source_name="ExampleProvider",
            competition="ENG-PREMIER-LEAGUE",
            purpose=purpose,
            at_utc=START,
        )
