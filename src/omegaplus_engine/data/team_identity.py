"""Explicit, deterministic provider-team identity crosswalks.

No fuzzy matching is performed: unresolved names remain unresolved until an
operator adds and reviews an explicit alias.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_ALIAS_COLUMNS = ("provider", "alias", "canonical_team_id", "canonical_name")


def normalize_team_name(value: str) -> str:
    """Normalize typography and whitespace without guessing team identity."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("team name must be a non-empty string")
    value = unicodedata.normalize("NFKC", value).casefold().strip()
    value = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in value)
    return re.sub(r"\s+", " ", value).strip()


@dataclass(frozen=True, slots=True)
class TeamAlias:
    provider: str
    alias: str
    canonical_team_id: str
    canonical_name: str

    def __post_init__(self) -> None:
        for field in ("provider", "alias", "canonical_team_id", "canonical_name"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")


@dataclass(frozen=True, slots=True)
class TeamResolution:
    provider: str
    supplied_name: str
    normalized_name: str
    status: str
    canonical_team_id: str | None = None
    canonical_name: str | None = None


class TeamIdentityCrosswalk:
    """Resolve provider team names only through reviewed, explicit aliases."""

    def __init__(self, aliases: Iterable[TeamAlias]):
        self._aliases: dict[tuple[str, str], TeamAlias] = {}
        for row in aliases:
            provider = row.provider.strip().casefold()
            key = (provider, normalize_team_name(row.alias))
            previous = self._aliases.get(key)
            if previous is not None:
                if previous.canonical_team_id != row.canonical_team_id:
                    raise ValueError(
                        f"conflicting aliases for provider={provider!r}, alias={row.alias!r}"
                    )
                raise ValueError(
                    f"duplicate alias for provider={provider!r}, alias={row.alias!r}"
                )
            self._aliases[key] = row

    @classmethod
    def from_csv(cls, path: str | Path) -> "TeamIdentityCrosswalk":
        with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != _ALIAS_COLUMNS:
                raise ValueError("CSV header does not match team alias schema")
            aliases = []
            for line, row in enumerate(reader, start=2):
                try:
                    aliases.append(TeamAlias(**row))
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"line {line}: invalid team alias: {exc}") from exc
        return cls(aliases)

    def resolve(self, provider: str, supplied_name: str) -> TeamResolution:
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string")
        normalized = normalize_team_name(supplied_name)
        alias = self._aliases.get((provider.strip().casefold(), normalized))
        if alias is None:
            return TeamResolution(provider, supplied_name, normalized, "unresolved")
        return TeamResolution(
            provider, supplied_name, normalized, "matched",
            alias.canonical_team_id, alias.canonical_name,
        )
