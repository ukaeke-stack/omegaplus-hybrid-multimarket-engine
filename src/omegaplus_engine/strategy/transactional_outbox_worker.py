"""Supervised polling lifecycle for an outbox dispatcher.

This worker provides cooperative stop, bounded polling, and cycle-level error
isolation. It cannot interrupt a blocking handler or renew that handler's lease
while the handler is running; those require a separate lease-keeper integration.
Telemetry callback failures are isolated from delivery so observability outages
do not silently terminate the polling loop.
"""
from __future__ import annotations

from typing import Callable

from omegaplus_engine.strategy.transactional_outbox_dispatcher import OutboxDispatcher


class OutboxWorker:
    """Run dispatch cycles until stopped, bounded, or explicitly failed by a sink."""

    def __init__(
        self,
        *,
        dispatcher: OutboxDispatcher,
        stop_requested: Callable[[], bool],
        wait: Callable[[float], object],
        poll_interval_seconds: float = 1.0,
        on_cycle: Callable[[dict[str, object]], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        if not callable(stop_requested):
            raise ValueError("stop_requested must be callable")
        if not callable(wait):
            raise ValueError("wait must be callable")
        if isinstance(poll_interval_seconds, bool) or not isinstance(poll_interval_seconds, (int, float)) or poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        if on_cycle is not None and not callable(on_cycle):
            raise ValueError("on_cycle must be callable")
        if on_error is not None and not callable(on_error):
            raise ValueError("on_error must be callable")
        self.dispatcher = dispatcher
        self.stop_requested = stop_requested
        self.wait = wait
        self.poll_interval_seconds = float(poll_interval_seconds)
        self.on_cycle = on_cycle
        self.on_error = on_error

    def run(self, *, max_cycles: int | None = None) -> dict[str, object]:
        """Poll until stop is requested; max_cycles is intended for bounded runs/tests."""
        if max_cycles is not None and (
            isinstance(max_cycles, bool) or not isinstance(max_cycles, int) or max_cycles < 1
        ):
            raise ValueError("max_cycles must be a positive integer when provided")

        cycles = 0
        claimed = 0
        delivered = 0
        failed = 0
        worker_errors = 0
        callback_errors = 0
        stop_reason = "stop_requested"

        while not self.stop_requested():
            if max_cycles is not None and cycles >= max_cycles:
                stop_reason = "max_cycles"
                break
            cycles += 1
            try:
                result = self.dispatcher.dispatch_once()
            except Exception as exc:
                worker_errors += 1
                result = {
                    "worker_id": self.dispatcher.worker_id,
                    "claimed": 0,
                    "outcomes": [],
                    "cycle_error": f"{type(exc).__name__}: {exc}",
                }
                if self.on_error is not None:
                    try:
                        self.on_error(exc)
                    except Exception:
                        callback_errors += 1
            claimed += int(result.get("claimed", 0))
            outcomes = result.get("outcomes", [])
            delivered += sum(1 for item in outcomes if item.get("status") == "delivered")
            failed += sum(1 for item in outcomes if item.get("status") != "delivered")
            if self.on_cycle is not None:
                try:
                    self.on_cycle(result)
                except Exception:
                    callback_errors += 1
            if int(result.get("claimed", 0)) == 0:
                self.wait(self.poll_interval_seconds)

        return {
            "worker_id": self.dispatcher.worker_id,
            "cycles": cycles,
            "claimed": claimed,
            "delivered": delivered,
            "failed": failed,
            "worker_errors": worker_errors,
            "callback_errors": callback_errors,
            "stop_reason": stop_reason,
        }
