"""Data ingestion, canonicalization and persistence components."""

from omegaplus_engine.data.fixture_pipeline import (
    FixtureImportResult,
    FixtureSourceAdapter,
    import_registered_fixtures,
)
from omegaplus_engine.data.fixture_store import FixtureStore
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    VerifiedResultConsensus,
    reconcile_result_sources,
)

__all__ = [
    "FixtureImportResult",
    "FixtureSourceAdapter",
    "FixtureStore",
    "ResultSourceTrustPolicy",
    "VerifiedResultConsensus",
    "import_registered_fixtures",
    "reconcile_result_sources",
]
