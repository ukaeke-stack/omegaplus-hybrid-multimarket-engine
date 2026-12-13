"""Explicit provider competition identity crosswalks.

Competition labels are never fuzzy-matched. Country is part of the alias key
so identical league names in different countries cannot silently collide.
Season is deliberately not used as identity: competition identity persists
across seasons, while season compatibility is checked by fixture reconciliation.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_ALIAS_COLUMNS = (
    "provider", "alias", "country", "canonical_competition_id",
    "canonical_name",
)


def _normalize(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    value = unicodedata.normalize("NFKC", value).casefold().strip()
    value = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch
        for ch in value
    )
    return re.sub(r"\s+", " ", value).strip()


def normalize_competition_name(value: str) -> str:
    """Normalize typography and whitespace, without guessing identity."""
    return _normalize(value, "competition name")


def normalize_country(value: str) -> str:
    """Normalize a country label for exact crosswalk-key comparison."""
    return _normalize(value, "country")


@dataclass(frozen=True, slots=True)
class CompetitionAlias:
    provider: str
    alias: str
    country: str
    canonical_competition_id: str
    canonical_name: str

    def __post_init__(self) -> None:
        for field in (
            "provider", "alias", "country",
            "canonical_competition_id", "canonical_name",
        ):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")


@dataclass(frozen=True, slots=True)
class CompetitionResolution:
    provider: str
    supplied_name: str
    supplied_country: str
    normalized_name: str
    normalized_country: str
    status: str
    canonical_competition_id: str | None = None
    canonical_name: str | None = None


class CompetitionIdentityCrosswalk:
    """Resolve competition labels using reviewed provider+country aliases."""

    def __init__(self, aliases: Iterable[CompetitionAlias]):
        self._aliases: dict[tuple[str, str, str], CompetitionAlias] = {}
        for row in aliases:
            key = (
                _normalize(row.provider, "provider"),
                normalize_country(row.country),
                normalize_competition_name(row.alias),
            )
            previous = self._aliases.get(key)
            if previous is not None:
                if previous.canonical_competition_id != row.canonical_competition_id:
                    raise ValueError(
                        "conflicting competition aliases for "
                        f"provider={key[0]!r}, country={key[1]!r}, alias={key[2]!r}"
                    )
                raise ValueError(
                    "duplicate competition alias for "
                    f"provider={key[0]!r}, country={key[1]!r}, alias={key[2]!r}"
                )
            self._aliases[key] = row

    @classmethod
    def from_csv(cls, path: str | Path) -> "CompetitionIdentityCrosswalk":
        with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != _ALIAS_COLUMNS:
                raise ValueError("CSV header does not match competition alias schema")
            aliases = []
            for line, row in enumerate(reader, start=2):
                try:
                    aliases.append(CompetitionAlias(**row))
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"line {line}: invalid competition alias: {exc}"
                    ) from exc
        return cls(aliases)

    def resolve(
        self, provider: str, supplied_name: str, supplied_country: str
    ) -> CompetitionResolution:
        normalized_provider = _normalize(provider, "provider")
        normalized_name = normalize_competition_name(supplied_name)
        normalized_country = normalize_country(supplied_country)
        alias = self._aliases.get(
            (normalized_provider, normalized_country, normalized_name)
        )
        if alias is None:
            return CompetitionResolution(
                provider, supplied_name, supplied_country,
                normalized_name, normalized_country, "unresolved",
            )
        return CompetitionResolution(
            provider, supplied_name, supplied_country,
            normalized_name, normalized_country, "matched",
            alias.canonical_competition_id, alias.canonical_name,
        )
