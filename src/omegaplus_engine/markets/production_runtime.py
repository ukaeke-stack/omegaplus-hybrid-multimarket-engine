"""Fail-closed production wrapper for scheduled provider discovery."""
from __future__ import annotations

from collections.abc import Iterable, Callable
from datetime import datetime
from pathlib import Path

from .discovery import DiscoveryPolicy, DiscoveredMarket
from .polling import ProviderPollingRegistry
from .provider_candidate_registry import ProviderCandidateRegistry
from .registry import MarketDiscoveryRegistry
from .service import ScheduledDiscoveryResult, run_scheduled_discovery_cycle
from .supervisor import ScheduledDiscoverySupervisor
from .capture import CaptureAuthorization
from omegaplus_engine.data.observation_ledger import ObservationLedger


class ProductionProviderDiscoveryRuntime:
    """Bind the candidate registry as a mandatory gate for every production tick.

    This wrapper is intentionally explicit: production callers cannot omit or
    replace the registry through per-tick keyword arguments.
    """

    def __init__(
        self,
        *,
        candidate_registry: ProviderCandidateRegistry,
        market_registry: MarketDiscoveryRegistry,
        polling_registry: ProviderPollingRegistry,
        adapters: Iterable[object],
        intervals_seconds: dict[str, int],
        policy: DiscoveryPolicy,
        observation_ledger: ObservationLedger,
        capture_authorizations: dict[str, CaptureAuthorization],
        training_dispatch: Callable[[DiscoveredMarket], None] | None = None,
        clock: Callable[[], datetime],
    ) -> None:
        if not isinstance(candidate_registry, ProviderCandidateRegistry):
            raise TypeError("production requires a durable ProviderCandidateRegistry")
        if not callable(clock):
            raise ValueError("production clock must be callable")
        clock_now = clock()
        if not isinstance(clock_now, datetime) or clock_now.tzinfo is None or clock_now.utcoffset() is None:
            raise ValueError("production clock must return timezone-aware datetimes")
        if not isinstance(observation_ledger, ObservationLedger):
            raise TypeError("production requires an ObservationLedger")
        for label, store in (
            ("candidate registry", candidate_registry),
            ("market registry", market_registry),
            ("polling registry", polling_registry),
            ("observation ledger", observation_ledger),
        ):
            raw_path = store.database if label == "observation ledger" else store.path
            path = Path(raw_path)
            if str(path) == ":memory:" or not path.is_absolute():
                raise ValueError(f"production {label} must use an absolute durable database path")
        paths = {
            str(Path(store.database if isinstance(store, ObservationLedger) else store.path).resolve())
            for store in (candidate_registry, market_registry, polling_registry, observation_ledger)
        }
        if len(paths) != 4:
            raise ValueError("production registries and observation ledger require separate database files")
        if not capture_authorizations:
            raise ValueError("production requires explicit provider capture authorizations")
        if set(capture_authorizations) - set(policy.authorized_providers):
            raise ValueError("capture authorizations must be within the provider allowlist")
        self._candidate_registry = candidate_registry
        self._market_registry = market_registry
        self._polling_registry = polling_registry
        self._adapters = tuple(adapters)
        self._intervals = dict(intervals_seconds)
        self._policy = policy
        self._ledger = observation_ledger
        self._authorizations = dict(capture_authorizations)
        self._training_dispatch = training_dispatch
        self._clock = clock

    def run_tick(self, *, now: datetime) -> ScheduledDiscoveryResult:
        """Execute one tick with registry gating and raw observation capture forced."""
        return run_scheduled_discovery_cycle(
            self._adapters,
            self._market_registry,
            self._polling_registry,
            now=now,
            intervals_seconds=self._intervals,
            policy=self._policy,
            training_dispatch=self._training_dispatch,
            clock=self._clock,
            observation_ledger=self._ledger,
            capture_authorizations=self._authorizations,
            provider_candidate_registry=self._candidate_registry,
        )

    def create_supervisor(
        self,
        *,
        interval_seconds: float,
        maximum_error_backoff_seconds: float = 900.0,
        on_failure: Callable[[object], None] | None = None,
    ) -> ScheduledDiscoverySupervisor:
        """Create a supervisor whose every tick re-enters this runtime's gates.

        The closure obtains a fresh timestamp from the configured clock and
        delegates to run_tick; callers cannot replace the provider registry,
        capture authorizations, or production policy through supervisor kwargs.
        """
        def gated_tick() -> ScheduledDiscoveryResult:
            now = self._clock()
            if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("production clock must return timezone-aware datetimes")
            return self.run_tick(now=now)

        return ScheduledDiscoverySupervisor(
            gated_tick,
            interval_seconds=interval_seconds,
            maximum_error_backoff_seconds=maximum_error_backoff_seconds,
            on_failure=on_failure,
        )
