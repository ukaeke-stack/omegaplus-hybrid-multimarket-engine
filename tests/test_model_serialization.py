from copy import deepcopy
from datetime import datetime, timezone
import json

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.models.expected_goals import fit_expected_goals_model
from omegaplus_engine.models.serialization import (
    load_model, model_from_dict, model_to_dict, save_model,
)


def _registry():
    return {"test": DataSource("test", "Synthetic test provider", "manual", enabled=True, training_approved=True)}

def _history():
    rows = []
    values = [("A", "B", 2, 1), ("B", "A", 0, 2), ("A", "C", 3, 0),
              ("C", "B", 1, 2), ("B", "C", 1, 1)]
    for index, (home, away, hg, ag) in enumerate(values, start=1):
        rows.append(MatchRecord(
            str(index), datetime(2025, 8, index, 15, tzinfo=timezone.utc),
            "League", home, away, hg, ag, "test",
            datetime(2025, 9, 1, tzinfo=timezone.utc),
        ))
    return rows


def _model():
    return fit_expected_goals_model(
        _history(), fit_cutoff_utc=datetime(2025, 8, 10, tzinfo=timezone.utc), source_registry=_registry()
    )


def test_dict_round_trip_preserves_predictions():
    model = _model()
    restored = model_from_dict(model_to_dict(model))
    expected = model.predict(home_team="A", away_team="B", competition="League")
    actual = restored.predict(home_team="A", away_team="B", competition="League")
    assert actual == expected


def test_file_round_trip(tmp_path):
    path = tmp_path / "model.json"
    save_model(_model(), path)
    assert load_model(path).training_rows == 5
    assert json.loads(path.read_text())["schema"] == "omegaplus-expected-goals-v2"


@pytest.mark.parametrize("mutate", [
    lambda p: p.update(schema="unknown"),
    lambda p: p.update(training_rows=0),
    lambda p: p.update(prior_strength=float("nan")),
    lambda p: p.update(unexpected=True),
    lambda p: p.update(fit_cutoff_utc="2025-08-10T00:00:00"),
])
def test_rejects_malformed_payload(mutate):
    payload = deepcopy(model_to_dict(_model()))
    mutate(payload)
    with pytest.raises(ValueError):
        model_from_dict(payload)


def test_rejects_duplicate_team_keys():
    payload = model_to_dict(_model())
    payload["team_home"].append(dict(payload["team_home"][0]))
    with pytest.raises(ValueError, match="duplicate team rate key"):
        model_from_dict(payload)


def test_load_rejects_invalid_json(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not-json")
    with pytest.raises(ValueError, match="valid model JSON"):
        load_model(path)


def test_serialization_preserves_training_fingerprint():
    model = _model()
    restored = model_from_dict(model_to_dict(model))
    assert restored.training_fingerprint == model.training_fingerprint


def test_rejects_invalid_training_fingerprint():
    payload = model_to_dict(_model())
    payload["training_fingerprint"] = "not-a-sha256"
    with pytest.raises(ValueError, match="training_fingerprint"):
        model_from_dict(payload)
