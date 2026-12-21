"""Stable Linux monotonic-clock domain identity.

The identifier is stable across process restarts within one kernel boot and changes
when the host reboots or the monotonic clock implementation changes. It deliberately
fails closed when the kernel boot ID or clock metadata cannot be established.
"""
from __future__ import annotations

import math
import sys
import time
import uuid
from pathlib import Path
from typing import Callable


DEFAULT_BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")


def linux_monotonic_clock_domain_id(
    *,
    boot_id_path: str | Path = DEFAULT_BOOT_ID_PATH,
    clock_info: Callable[[str], object] = time.get_clock_info,
    platform: str | None = None,
) -> str:
    """Return a stable host-boot + monotonic-implementation identity.

    No process ID, random value, hostname guess, or wall-clock value is used.
    Call this before starting a transport attempt; failure means the caller must
    not persist a monotonic sample without another trusted clock-domain provider.
    """
    active_platform = sys.platform if platform is None else platform
    if active_platform != "linux":
        raise RuntimeError("Linux boot-ID clock-domain adapter is unavailable")

    try:
        raw_boot_id = Path(boot_id_path).read_text(encoding="ascii").strip()
        boot_id = str(uuid.UUID(raw_boot_id))
    except (OSError, UnicodeError, ValueError, AttributeError) as exc:
        raise RuntimeError("cannot establish a valid Linux kernel boot ID") from exc

    try:
        info = clock_info("monotonic")
        implementation = info.implementation
        resolution = info.resolution
        adjustable = info.adjustable
    except (AttributeError, OSError, ValueError, TypeError) as exc:
        raise RuntimeError("cannot establish monotonic clock implementation") from exc

    if not isinstance(implementation, str) or not implementation.strip():
        raise RuntimeError("monotonic clock implementation is missing")
    if isinstance(resolution, bool) or not isinstance(resolution, (int, float)):
        raise RuntimeError("monotonic clock resolution is invalid")
    if not math.isfinite(resolution) or resolution <= 0:
        raise RuntimeError("monotonic clock resolution is invalid")
    if not isinstance(adjustable, bool):
        raise RuntimeError("monotonic clock adjustability metadata is invalid")

    normalized_implementation = implementation.strip()
    return (
        f"linux:{boot_id}:monotonic:{normalized_implementation}:"
        f"resolution={float(resolution):.17g}:adjustable={int(adjustable)}"
    )
