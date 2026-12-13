"""Explicit team-name normalization with collision protection."""

from __future__ import annotations


class TeamMapping:
    """Resolve provider team labels to canonical names using reviewed aliases.

    Fuzzy matching is deliberately excluded from this first implementation:
    ambiguous names must be reviewed, not silently merged.
    """

    def __init__(self, aliases: dict[str, str] | None = None) -> None:
        self._aliases: dict[str, str] = {}
        for alias, canonical in (aliases or {}).items():
            self.add(alias, canonical)

    @staticmethod
    def _key(value: str) -> str:
        return " ".join(value.casefold().split())

    def add(self, alias: str, canonical: str) -> None:
        if not alias.strip() or not canonical.strip():
            raise ValueError("team alias and canonical name must be non-empty")
        key = self._key(alias)
        existing = self._aliases.get(key)
        if existing is not None and existing != canonical.strip():
            raise ValueError(
                f"alias {alias!r} already maps to {existing!r}; "
                "resolve the collision explicitly"
            )
        self._aliases[key] = canonical.strip()

    def resolve(self, provider_name: str) -> str:
        if not provider_name.strip():
            raise ValueError("provider team name cannot be empty")
        return self._aliases.get(self._key(provider_name), provider_name.strip())

    def unresolved(self, provider_names: set[str]) -> tuple[str, ...]:
        return tuple(sorted(
            name for name in provider_names
            if self._key(name) not in self._aliases
        ))