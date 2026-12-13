"""Reviewed provider season aliases scoped to canonical competitions.

Season labels are never inferred from date patterns. A reviewed alias includes
an explicit date interval so rows outside the competition season are rejected.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

_COLUMNS = (
    "provider", "canonical_competition_id", "alias",
    "canonical_season_id", "canonical_label", "start_date", "end_date",
)


def normalize_season_label(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("season label must be a non-empty string")
    value = unicodedata.normalize("NFKC", value).casefold().strip()
    value = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch for ch in value
    )
    return re.sub(r"\s+", " ", value).strip()


@dataclass(frozen=True, slots=True)
class SeasonAlias:
    provider: str
    canonical_competition_id: str
    alias: str
    canonical_season_id: str
    canonical_label: str
    start_date: date
    end_date: date

    def __post_init__(self) -> None:
        for name in ("provider", "canonical_competition_id", "alias",
                     "canonical_season_id", "canonical_label"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if type(self.start_date) is not date or type(self.end_date) is not date:
            raise ValueError("season window boundaries must be date values, not datetimes")
        if self.end_date < self.start_date:
            raise ValueError("end_date cannot precede start_date")


@dataclass(frozen=True, slots=True)
class SeasonResolution:
    provider: str
    canonical_competition_id: str
    supplied_label: str
    normalized_label: str
    status: str
    canonical_season_id: str | None = None
    canonical_label: str | None = None


class SeasonIdentityCrosswalk:
    """Resolve season labels only within an explicit competition namespace."""

    def __init__(self, aliases: Iterable[SeasonAlias]):
        self._aliases: dict[tuple[str, str, str], SeasonAlias] = {}
        for row in aliases:
            key = (
                row.provider.strip().casefold(),
                row.canonical_competition_id.strip(),
                normalize_season_label(row.alias),
            )
            previous = self._aliases.get(key)
            if previous is not None:
                if previous.canonical_season_id != row.canonical_season_id:
                    raise ValueError(
                        f"conflicting season aliases for provider={key[0]!r}, "
                        f"competition={key[1]!r}, alias={row.alias!r}"
                    )
                raise ValueError(
                    f"duplicate season alias for provider={key[0]!r}, "
                    f"competition={key[1]!r}, alias={row.alias!r}"
                )
            self._aliases[key] = row

    @classmethod
    def from_csv(cls, path: str | Path) -> "SeasonIdentityCrosswalk":
        with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != _COLUMNS:
                raise ValueError("CSV header does not match season alias schema")
            aliases = []
            for line, row in enumerate(reader, start=2):
                try:
                    aliases.append(SeasonAlias(
                        provider=row["provider"],
                        canonical_competition_id=row["canonical_competition_id"],
                        alias=row["alias"],
                        canonical_season_id=row["canonical_season_id"],
                        canonical_label=row["canonical_label"],
                        start_date=date.fromisoformat(row["start_date"]),
                        end_date=date.fromisoformat(row["end_date"]),
                    ))
                except (TypeError, ValueError, KeyError) as exc:
                    raise ValueError(f"line {line}: invalid season alias: {exc}") from exc
        return cls(aliases)

    def resolve(
        self,
        provider: str,
        canonical_competition_id: str,
        supplied_label: str,
        match_date: date,
    ) -> SeasonResolution:
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string")
        if not isinstance(canonical_competition_id, str) or not canonical_competition_id.strip():
            raise ValueError("canonical_competition_id must be a non-empty string")
        if type(match_date) is not date:
            raise ValueError("match_date must be a date value, not a datetime")
        normalized = normalize_season_label(supplied_label)
        alias = self._aliases.get((
            provider.strip().casefold(), canonical_competition_id.strip(), normalized
        ))
        if alias is None:
            status = "unresolved"
            canonical_id = canonical_label = None
        elif not alias.start_date <= match_date <= alias.end_date:
            status = "outside_season_window"
            canonical_id = canonical_label = None
        else:
            status = "matched"
            canonical_id = alias.canonical_season_id
            canonical_label = alias.canonical_label
        return SeasonResolution(
            provider, canonical_competition_id, supplied_label, normalized,
            status, canonical_id, canonical_label,
        )
