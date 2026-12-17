"""Hardened systemd unit rendering and loopback readiness probes.

Rendering is side-effect free. Installing/enabling units is intentionally left to
an operator-controlled host deployment step; importing this module never calls
systemctl or writes host files.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit
from collections.abc import Sequence


_SERVICE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,127}$")


def _systemd_quote(argument: str) -> str:
    """Quote one systemd ExecStart token without invoking a shell."""
    if not isinstance(argument, str) or not argument or "\x00" in argument:
        raise ValueError("ExecStart arguments must be non-empty strings without NUL")
    escaped = (argument.replace("\\", "\\\\")
               .replace('"', '\\"')
               .replace("%", "%%")
               .replace("$", "$$"))
    return f'"{escaped}"'


@dataclass(frozen=True)
class SystemdServiceSpec:
    name: str
    description: str
    exec_start: Sequence[str]
    user: str
    working_directory: str
    environment_file: str | None = None
    restart_seconds: float = 5.0
    start_limit_burst: int = 5
    memory_max: str = "2G"

    def __post_init__(self) -> None:
        if not _SERVICE_NAME.fullmatch(self.name):
            raise ValueError("name must be a valid systemd service name")
        if not self.description or any(ch in self.description for ch in "\r\n"):
            raise ValueError("description must be a non-empty single line")
        if not isinstance(self.exec_start, Sequence) or isinstance(self.exec_start, (str, bytes)):
            raise ValueError("exec_start must be an argv sequence")
        if not self.exec_start or any(not isinstance(x, str) or not x for x in self.exec_start):
            raise ValueError("exec_start must contain non-empty arguments")
        if not self.exec_start[0].startswith("/"):
            raise ValueError("ExecStart executable must be an absolute path")
        if not self.user or self.user == "root" or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", self.user):
            raise ValueError("user must be a valid non-root service account")
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", self.working_directory):
            raise ValueError("working_directory must be an absolute path")
        if self.environment_file is not None and not re.fullmatch(r"/[A-Za-z0-9_./-]+", self.environment_file):
            raise ValueError("environment_file must be an absolute path")
        if isinstance(self.restart_seconds, bool) or not isinstance(self.restart_seconds, (int, float)) or self.restart_seconds <= 0:
            raise ValueError("restart_seconds must be positive")
        if isinstance(self.start_limit_burst, bool) or not isinstance(self.start_limit_burst, int) or self.start_limit_burst < 1:
            raise ValueError("start_limit_burst must be positive")
        if not re.fullmatch(r"[1-9][0-9]*(?:K|M|G|T)", self.memory_max):
            raise ValueError("memory_max must be a positive systemd size such as 2G")

    def render(self) -> str:
        """Return a hardened unit file; does not install or start the service."""
        lines = [
            "[Unit]",
            f"Description={self.description}",
            "Wants=network-online.target",
            "After=network-online.target",
            f"StartLimitIntervalSec=300",
            f"StartLimitBurst={self.start_limit_burst}",
            "",
            "[Service]",
            "Type=simple",
            f"User={self.user}",
            f"WorkingDirectory={self.working_directory}",
            "ExecStart=" + " ".join(_systemd_quote(arg) for arg in self.exec_start),
            "Restart=on-failure",
            f"RestartSec={self.restart_seconds:g}",
            "TimeoutStopSec=30",
            "KillMode=control-group",
            "NoNewPrivileges=true",
            "PrivateTmp=true",
            "ProtectSystem=strict",
            "ProtectHome=read-only",
            "ProtectKernelTunables=true",
            "ProtectKernelModules=true",
            "ProtectControlGroups=true",
            "RestrictSUIDSGID=true",
            "LockPersonality=true",
            "MemoryDenyWriteExecute=true",
            "RestrictNamespaces=true",
            "SystemCallArchitectures=native",
            f"MemoryMax={self.memory_max}",
        ]
        if self.environment_file is not None:
            lines.append(f"EnvironmentFile={self.environment_file}")
        lines.extend(["", "[Install]", "WantedBy=multi-user.target", ""])
        return "\n".join(lines)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LoopbackHTTPHealthProbe:
    """Bounded HTTP readiness check restricted to loopback addresses."""

    def __init__(self, url: str, *, timeout_seconds: float = 2.0) -> None:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
            "localhost", "127.0.0.1", "::1"
        }:
            raise ValueError("health URL must use HTTP(S) on loopback only")
        if parsed.username is not None or parsed.password is not None or not parsed.path:
            raise ValueError("health URL must have a path and no embedded credentials")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.url = url
        self.timeout_seconds = float(timeout_seconds)

    def __call__(self, _pid: int | None = None) -> bool:
        request = urllib.request.Request(
            self.url, headers={"Accept": "application/json", "User-Agent": "omegaplus-health-probe"}
        )
        try:
            with urllib.request.build_opener(_NoRedirectHandler).open(\n                request, timeout=self.timeout_seconds\n            ) as response:
                return 200 <= response.status < 300
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return False
