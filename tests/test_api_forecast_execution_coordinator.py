from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.api.coordinator import ForecastExecutionCoordinator
from omegaplus_engine.api.fixtures import FixtureSnapshot
from omegaplus_engine.api.requests import ForecastRequestRegistry
from omegaplus_engine.markets.contracts import Prediction
from omegaplus_engine.markets.router import MarketModelRouter

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)


def fixture(**changes):
    values = dict(
        match_id="match-1",
        competition_id="league-1",
        competition_name="Test League",
        country="Nigeria",
        season="2026/27",
        kickoff_utc=NOW + timedelta(days=1),
        home_team_id="home",
        home_team_name="Home FC",
        away_team_id="away",
        away_team_name="Away FC",
        status="scheduled",
        verification="verified",
        retrieved_at_utc=NOW,
        stale=False,
    )
    values.update(changes)
    return FixtureSnapshot(**values)


class StubSpecialist:
    market_id = "over_2_5"

    def __init__(self, *, fail=False):
        self.calls = 0
        self.fail = fail

    def predict(self, request):
        self.calls += 1
        if self.fail:
            raise RuntimeError("model runtime failure")
        return Prediction(
            match_id=request.match_id,
            market_id=request.market_id,
            probabilities={"over": 0.58, "under": 0.42},
            generated_at_utc=NOW + timedelta(minutes=1),
            model_id="goals-specialist",
            model_version="1.0.0",
            fit_cutoff_utc=NOW - timedelta(days=1),
            dataset_fingerprint="sha256:dataset",
            feature_version="features-v1",
        )


@pytest.fixture
def registry():
    value = ForecastRequestRegistry()
    yield value
    value.close()


def create_request(registry, market_ids=None):
    return registry.create(
        idempotency_key="key-1",
        match_id="match-1",
        market_ids=market_ids or ["over_2_5"],
        purpose="research",
        as_of_utc=NOW,
        fixture_eligible=True,
        created_at_utc=NOW,
    )


def coordinator(registry, model, snapshots, *, opt_in=True):
    calls = iter(snapshots)
    return ForecastExecutionCoordinator(
        registry=registry,
        router=MarketModelRouter({"over_2_5": model}, allow_research=True),
        fixture_provider=lambda match_id: next(calls),
        research_opt_in=opt_in,
        clock=lambda: NOW + timedelta(minutes=2),
    )


def test_execution_routes_exact_specialist_and_completes(registry):
    request = create_request(registry)
    model = StubSpecialist()
    result = coordinator(registry, model, [fixture(), fixture()]).execute(request.request_id)
    assert model.calls == 1
    assert result["request"]["status"] == "completed"
    assert result["forecasts"][0]["market_id"] == "over_2_5"
    assert result["forecasts"][0]["readiness"] == "research_only"
    assert result["abstentions"] == []
    assert [event["status"] for event in registry.events(request.request_id)] == [
        "queued", "running", "completed"
    ]


@pytest.mark.parametrize(
    ("snapshot", "opt_in", "reason"),
    [
        (fixture(stale=True), True, "STALE_FIXTURE_DATA"),
        (fixture(verification="unverified"), True, "FIXTURE_NOT_VERIFIED"),
        (fixture(status="live"), True, "FIXTURE_NOT_PREMATCH"),
        (fixture(), False, "RESEARCH_OPT_IN_REQUIRED"),
    ],
)
def test_blocked_gate_abstains_without_calling_specialist(registry, snapshot, opt_in, reason):
    request = create_request(registry)
    model = StubSpecialist()
    result = coordinator(registry, model, [snapshot], opt_in=opt_in).execute(request.request_id)
    assert model.calls == 0
    assert result["request"]["status"] == "abstained"
    assert result["abstentions"][0]["abstention"]["code"] == reason


def test_fixture_change_on_second_read_abstains_before_running(registry):
    request = create_request(registry)
    model = StubSpecialist()
    result = coordinator(
        registry, model, [fixture(), fixture(status="postponed")]
    ).execute(request.request_id)
    assert model.calls == 0
    assert result["request"]["status"] == "abstained"
    assert [event["status"] for event in registry.events(request.request_id)] == [
        "queued", "abstained"
    ]


def test_specialist_runtime_error_marks_failed_and_propagates(registry):
    request = create_request(registry)
    model = StubSpecialist(fail=True)
    with pytest.raises(RuntimeError, match="model runtime failure"):
        coordinator(registry, model, [fixture(), fixture()]).execute(request.request_id)
    assert registry.get(request.request_id).status == "failed"
    assert registry.events(request.request_id)[-1]["reason_code"] == "SPECIALIST_EXECUTION_FAILED"


def test_non_queued_request_cannot_be_executed_again(registry):
    request = create_request(registry)
    model = StubSpecialist()
    runner = coordinator(registry, model, [fixture(), fixture()])
    runner.execute(request.request_id)
    with pytest.raises(ValueError, match="only queued"):
        runner.execute(request.request_id)



def test_available_market_executes_when_another_requested_market_is_planned(registry):
    request = create_request(registry, ["over_2_5", "over_0_5"])
    model = StubSpecialist()
    result = coordinator(registry, model, [fixture(), fixture()]).execute(request.request_id)

    assert model.calls == 1
    assert result["outcome"] == "partial"
    assert result["request"]["status"] == "completed"
    assert [item["market_id"] for item in result["forecasts"]] == ["over_2_5"]
    assert result["abstentions"][0]["market_id"] == "over_0_5"
    assert result["abstentions"][0]["abstention"]["code"] == "MARKET_PLANNED"
    assert [event["status"] for event in registry.events(request.request_id)] == [
        "queued", "running", "completed"
    ]


def test_all_market_abstentions_produce_terminal_abstained_request(registry):
    request = create_request(registry, ["over_0_5", "over_1_5"])
    model = StubSpecialist()
    result = coordinator(registry, model, [fixture(), fixture()]).execute(request.request_id)

    assert model.calls == 0
    assert result["outcome"] == "abstained"
    assert result["request"]["status"] == "abstained"
    assert result["forecasts"] == []
    assert [item["abstention"]["code"] for item in result["abstentions"]] == [
        "MARKET_PLANNED", "MARKET_PLANNED"
    ]
    assert [event["status"] for event in registry.events(request.request_id)] == [
        "queued", "running", "abstained"
    ]


def test_request_remains_running_until_all_market_outcomes_are_collected(registry):
    request = create_request(registry, ["over_2_5", "over_0_5"])

    class InspectingSpecialist(StubSpecialist):
        def predict(self, prediction_request):
            assert registry.get(request.request_id).status == "running"
            return super().predict(prediction_request)

    model = InspectingSpecialist()
    result = coordinator(registry, model, [fixture(), fixture()]).execute(request.request_id)

    assert result["outcome"] == "partial"
    assert registry.get(request.request_id).status == "completed"
    assert len(registry.events(request.request_id)) == 3
