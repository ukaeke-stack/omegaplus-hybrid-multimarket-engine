"""Explicit, scope-aware team-name normalization with collision protection."""
from __future__ import annotations

import re
from collections.abc import Iterable


class TeamMapping:
    """Resolve reviewed aliases; never merge teams using fuzzy similarity.

    Aliases may be global or scoped to a provider and/or competition. Resolution
    prefers the most specific matching scope and rejects equally specific
    conflicting matches.
    """

    def __init__(self, aliases: dict[str, str] | None = None) -> None:
        self._aliases: dict[tuple[str, str | None, str | None], str] = {}
        for alias, canonical in (aliases or {}).items():
            self.add(alias, canonical)

    @staticmethod
    def _key(value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("team name must be a non-empty string")
        # Treat punctuation, case and repeated whitespace consistently.
        normalized = re.sub(r"[^a-z0-9]+", "", value.casefold())
        if not normalized:
            raise ValueError("team name must contain at least one letter or digit")
        return normalized

    @staticmethod
    def _scope(value: str | None, field: str) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} scope must be a non-empty string")
        return value.strip().casefold()

    def add(
        self,
        alias: str,
        canonical: str,
        *,
        provider: str | None = None,
        competition: str | None = None,
    ) -> None:
        if not isinstance(canonical, str) or not canonical.strip():
            raise ValueError("team alias and canonical name must be non-empty")
        key = (
            self._key(alias),
            self._scope(provider, "provider"),
            self._scope(competition, "competition"),
        )
        value = canonical.strip()
        existing = self._aliases.get(key)
        if existing is not None and existing != value:
            raise ValueError(
                f"alias {alias!r} already maps to {existing!r} in this scope; "
                "resolve the collision explicitly"
            )
        self._aliases[key] = value

    def resolve(
        self,
        provider_name: str,
        *,
        provider: str | None = None,
        competition: str | None = None,
    ) -> str:
        normalized = self._key(provider_name)
        provider_key = self._scope(provider, "provider")
        competition_key = self._scope(competition, "competition")
        candidates: list[tuple[int, str]] = []
        for (alias, alias_provider, alias_competition), canonical in self._aliases.items():
            if alias != normalized:
                continue
            if alias_provider is not None and alias_provider != provider_key:
                continue
            if alias_competition is not None and alias_competition != competition_key:
                continue
            specificity = int(alias_provider is not None) + int(alias_competition is not None)
            candidates.append((specificity, canonical))
        if not candidates:
            return provider_name.strip()
        best = max(score for score, _ in candidates)
        winners = {name for score, name in candidates if score == best}
        if len(winners) > 1:
            raise ValueError(
                f"ambiguous team alias {provider_name!r}; matching rules disagree: "
                f"{', '.join(sorted(winners))}"
            )
        return next(iter(winners))

    def unresolved(
        self,
        provider_names: Iterable[str],
        *,
        provider: str | None = None,
        competition: str | None = None,
    ) -> tuple[str, ...]:
        unresolved_names = []
        for name in provider_names:
            if self.resolve(name, provider=provider, competition=competition) == name.strip():
                unresolved_names.append(name)
        return tuple(sorted(set(unresolved_names), key=str.casefold))
