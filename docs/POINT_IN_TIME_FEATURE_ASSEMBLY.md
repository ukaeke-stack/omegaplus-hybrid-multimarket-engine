# Point-in-time historical feature assembly

`build_point_in_time_feature_assembly` creates target-specific feature rows from canonical match records and the upstream historical eligibility manifest.

## Per-target temporal boundary

For each target, the target's canonical kickoff is the feature cutoff. A source match is considered only when:

- its match ID differs from the target match ID;
- its kickoff timestamp is strictly earlier than the target kickoff;
- its eligibility-manifest decision is true;
- its independently evidenced availability timestamp is strictly earlier than the target kickoff.

Equal kickoff timestamps and availability exactly at kickoff are excluded. Retrieval time is not substituted for availability. A source row excluded by rights, timestamp, availability evidence, or team-identity gates cannot enter the features.

## Feature families

The output contains recent overall and venue-specific team summaries, head-to-head results from the target home team's perspective, and a same-competition scoring baseline. Empty samples return null rates/averages rather than fabricated zeroes. Every feature family has a separate provenance list containing source match IDs, availability timestamps, evidence references, source IDs/URLs and licence references.

The feature row includes target identity and kickoff but does not serialize target scores or target labels. Target outcomes are not used in feature calculations. The deterministic assembly fingerprint binds the requested target order, window settings and assembled feature/provenance rows. It deliberately does not hash target score fields: changing a target result without changing its pre-kickoff history leaves the feature rows and their fingerprint unchanged. The upstream eligibility-manifest fingerprint is returned separately as lineage metadata.

## Boundaries

This is feature assembly only. It does not create labels, training examples, model parameters, probabilities or forecasts. It does not independently verify contracts or provider rights, assess dataset representativeness, train a model, or authorize production use. Training authorization and production readiness remain false.
