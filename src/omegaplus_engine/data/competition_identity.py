"""Explicit provider competition identity crosswalks.

Competition names and IDs are provider-specific. Only reviewed aliases are
resolved; the module never infers equivalence from similar names.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_COLUMNS = ("provider", "alias", "canonical_competition_id", "canonical_name")


def normalize_competition_name(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("competition name must be a non-empty string")
    value = unicodedata.normalize("NFKC", value).casefold().strip()
    value = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch for ch in value
    )
    return re.sub(r"\\s+", " ", value).strip()


@dataclass(frozen=True, slots=True)
class CompetitionAlias:
    provider: str
    alias: str
    canonical_competition_id: str
    canonical_name: str

    def __post_init__(self) -> None:
        for field in _COLUMNS:
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")


@dataclass(frozen=True, slots=True)
class CompetitionResolution:
    provider: str
    supplied_name: str
    normalized_name: str
    status: str
    canonical_competition_id: str | None = None
    canonical_name: str | None = None


class CompetitionIdentityCrosswalk:
    """Resolve provider competition labels through explicit reviewed aliases."""

    def __init__(self, aliases: Iterable[CompetitionAlias]):
        self._aliases: dict[tuple[str, str], CompetitionAlias] = {}
        for row in aliases:
            key = (row.provider.strip().casefold(), normalize_competition_name(row.alias))
            previous = self._aliases.get(key)
            if previous is not None:
                if previous.canonical_competition_id != row.canonical_competition_id:
                    raise ValueError(
                        f"conflicting aliases for provider={key[0]!r}, alias={row.alias!r}"
                    )
                raise ValueError(
                    f"duplicate alias for provider={key[0]!r}, alias={row.alias!r}"
                )
            self._aliases[key] = row

    @classmethod
    def from_csv(cls, path: str | Path) -> "CompetitionIdentityCrosswalk":
        with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != _COLUMNS:
                raise ValueError("CSV header does not match competition alias schema")
            aliases = []
            for line, row in enumerate(reader, start=2):
                try:
                    aliases.append(CompetitionAlias(**row))
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"line {line}: invalid competition alias: {exc}") from exc
        return cls(aliases)

    def resolve(self, provider: str, supplied_name: str) -> CompetitionResolution:
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string")
        normalized = normalize_competition_name(supplied_name)
        alias = self._aliases.get((provider.strip().casefold(), normalized))
        if alias is None:
            return CompetitionResolution(provider, supplied_name, normalized, "unresolved")
        return CompetitionResolution(
            provider, supplied_name, normalized, "matched",
            alias.canonical_competition_id, alias.canonical_name,
        )
