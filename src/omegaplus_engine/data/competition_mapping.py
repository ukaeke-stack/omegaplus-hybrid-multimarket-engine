"""Explicit provider/competition-scoped competition identity mapping.

No fuzzy similarity or guessed league equivalence is used. Unreviewed labels
remain unchanged, so reconciliation fails closed when aliases are unknown.
"""
from __future__ import annotations

import re


class CompetitionMapping:
    """Resolve reviewed competition aliases with collision protection."""

    def __init__(self, aliases: dict[str, str] | None = None) -> None:
        self._aliases: dict[tuple[str, str | None], str] = {}
        for alias, canonical in (aliases or {}).items():
            self.add(alias, canonical)

    @staticmethod
    def _key(value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("competition name must be a non-empty string")
        normalized = re.sub(r"[^a-z0-9]+", "", value.casefold())
        if not normalized:
            raise ValueError("competition name must contain at least one letter or digit")
        return normalized

    @staticmethod
    def _provider(value: str | None) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError("provider scope must be a non-empty string")
        return value.strip().casefold()

    def add(
        self, alias: str, canonical: str, *, provider: str | None = None
    ) -> None:
        if not isinstance(canonical, str) or not canonical.strip():
            raise ValueError("competition alias and canonical name must be non-empty")
        key = (self._key(alias), self._provider(provider))
        value = canonical.strip()
        existing = self._aliases.get(key)
        if existing is not None and existing != value:
            raise ValueError(
                f"competition alias {alias!r} already maps to {existing!r} "
                "in this scope; resolve the collision explicitly"
            )
        self._aliases[key] = value

    def resolve(self, provider_name: str, *, provider: str | None = None) -> str:
        normalized = self._key(provider_name)
        provider_key = self._provider(provider)
        exact = self._aliases.get((normalized, provider_key))
        if exact is not None:
            return exact
        return self._aliases.get((normalized, None), provider_name.strip())
