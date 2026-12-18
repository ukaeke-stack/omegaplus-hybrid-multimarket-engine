"""Fail-closed endpoint policy for approved football-data providers."""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
from types import MappingProxyType
from typing import Mapping
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class ProviderEndpointPolicy:
    """Bind each source ID to exact HTTPS hostnames; wildcard hosts are forbidden."""

    hosts_by_source: Mapping[str, frozenset[str]]

    def __post_init__(self) -> None:
        normalized: dict[str, frozenset[str]] = {}
        for source_id, hosts in self.hosts_by_source.items():
            source = source_id.strip()
            if not source or source != source_id:
                raise ValueError("source IDs must be non-empty and normalized")
            if not hosts:
                raise ValueError("each approved source must have at least one host")
            clean: set[str] = set()
            for host in hosts:
                value = host.strip().lower().rstrip(".")
                if not value or value != host.lower() or "*" in value:
                    raise ValueError("approved hosts must be exact normalized hostnames")
                try:
                    ipaddress.ip_address(value)
                except ValueError:
                    pass
                else:
                    raise ValueError("IP-literal provider hosts are not permitted")
                if "/" in value or "@" in value or ":" in value:
                    raise ValueError("approved host must contain only a hostname")
                clean.add(value)
            normalized[source] = frozenset(clean)
        object.__setattr__(self, "hosts_by_source", MappingProxyType(normalized))

    def validate(self, source_id: str, url: str) -> None:
        """Reject non-HTTPS, credentialed, unapproved, or ambiguous endpoints."""
        try:
            parsed = urlsplit(url)
            host = parsed.hostname
            port = parsed.port
        except (TypeError, ValueError):
            raise ValueError("provider endpoint URL is invalid") from None
        approved = self.hosts_by_source.get(source_id)
        if parsed.scheme.lower() != "https":
            raise PermissionError("provider endpoint must use HTTPS")
        if not host or host.lower().rstrip(".") not in (approved or frozenset()):
            raise PermissionError("provider endpoint host is not approved for this source")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("provider endpoint URL must not contain credentials")
        if port not in (None, 443):
            raise PermissionError("provider endpoint port is not approved")
        if parsed.fragment:
            raise ValueError("provider endpoint URL must not contain a fragment")
        if not approved:
            raise PermissionError("source has no approved provider endpoints")
