from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.season_identity import (
    SeasonAlias,
    SeasonIdentityCrosswalk,
)


def registry():
    return SeasonIdentityCrosswalk([
        SeasonAlias(
            "provider-a", "eng-1", "2024/25", "eng-1:2024-25",
            "2024-25", date(2024, 8, 1), date(2025, 6, 30),
        ),
        SeasonAlias(
            "provider-b", "eng-1", "2024-2025", "eng-1:2024-25",
            "2024-25", date(2024, 8, 1), date(2025, 6, 30),
        ),
    ])


def test_provider_season_labels_resolve_to_same_canonical_season():
    crosswalk = registry()
    a = crosswalk.resolve("provider-a", "eng-1", "2024/25", date(2024, 9, 1))
    b = crosswalk.resolve("provider-b", "eng-1", "2024-2025", date(2025, 5, 1))
    assert a.status == b.status == "matched"
    assert a.canonical_season_id == b.canonical_season_id == "eng-1:2024-25"


def test_unknown_season_is_not_inferred():
    result = registry().resolve("provider-a", "eng-1", "2025/26", date(2025, 9, 1))
    assert result.status == "unresolved"
    assert result.canonical_season_id is None


def test_match_date_outside_reviewed_season_window_is_rejected():
    result = registry().resolve("provider-a", "eng-1", "2024/25", date(2025, 7, 1))
    assert result.status == "outside_season_window"
    assert result.canonical_season_id is None


def test_season_alias_is_scoped_to_competition():
    result = registry().resolve("provider-a", "esp-1", "2024/25", date(2024, 9, 1))
    assert result.status == "unresolved"


def test_conflicting_alias_is_rejected():
    with pytest.raises(ValueError, match="conflicting season aliases"):
        SeasonIdentityCrosswalk([
            SeasonAlias("provider-a", "eng-1", "2024/25", "eng-1:2024-25",
                        "2024-25", date(2024, 8, 1), date(2025, 6, 30)),
            SeasonAlias("PROVIDER-A", "eng-1", "2024-25", "eng-1:2025-26",
                        "2025-26", date(2025, 8, 1), date(2026, 6, 30)),
        ])


def test_invalid_season_window_is_rejected():
    with pytest.raises(ValueError, match="end_date"):
        SeasonAlias("provider-a", "eng-1", "2024/25", "eng-1:2024-25",
                    "2024-25", date(2025, 6, 30), date(2024, 8, 1))


def test_datetime_is_rejected_for_season_window_boundaries():
    with pytest.raises(ValueError, match="date values"):
        SeasonAlias(
            "provider-a", "eng-1", "2024/25", "eng-1:2024-25",
            "2024-25", datetime(2024, 8, 1, tzinfo=timezone.utc),
            date(2025, 6, 30),
        )


def test_datetime_is_rejected_as_match_date():
    with pytest.raises(ValueError, match="not a datetime"):
        registry().resolve(
            "provider-a", "eng-1", "2024/25",
            datetime(2024, 9, 1, tzinfo=timezone.utc),
        )
