# Champion shadow runtime adapter

`run_champion_shadow_forecast` loads the active champion configuration from `ChampionRegistry` and executes it through the existing strategy runner in shadow-only mode.

Before execution it verifies:
- A champion exists for the requested market.
- The stored candidate manifest reconstructs to the recorded candidate ID.
- The strategy configuration fingerprint matches the immutable champion snapshot.
- The configured code version exactly matches the executing runtime version.
- The fit cutoff is earlier than the forecast timestamp.
- The forecast timestamp is not earlier than champion activation.

The result includes the champion version ID, candidate ID, configuration fingerprint, fit cutoff, forecast timestamp, and underlying research forecast.

This adapter is not production serving. The underlying runner still labels outputs `research_forecast_not_validated`; the wrapper labels them `shadow_forecast_not_production` and explicitly sets production eligibility and deployment authorization to false. A scheduler, settled-result reconciliation, shadow evidence aggregator, monitoring policy, and production serving adapter remain separate work.
