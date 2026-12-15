# Separate historical outcome labels

The historical outcome label builder creates a target-outcome artifact separately from the partitioned point-in-time feature output.

## Supported market

The market catalogue currently enables only Over 2.5 for research. This increment therefore emits exactly one binary label contract:
- over: combined regulation-time home and away goals are at least three;
- under: combined regulation-time home and away goals are fewer than three.

Planned catalogue markets are rejected. No other market labels are inferred from this scoreline.

## Independent label-purpose gates

Label-purpose rights approval is supplied as a separate explicit match-ID set. Feature-history approval does not grant permission to use a result as a training label. Each label also requires an explicit final-result confirmation plus an independently supplied result-availability timestamp and evidence reference. Availability must be at or after the target kickoff and strictly before the label cutoff. Missing approval, missing evidence, pre-kickoff availability, and late availability are recorded as exclusions.

## Separation from features

The function reads the target score only to construct the separate label artifact. It never edits feature rows, adds labels to feature provenance, or changes the feature assembly fingerprint. Label output is keyed by target match ID and partition. Its fingerprint binds the feature assembly, partition and eligibility fingerprints, cutoff, labels and exclusions.

This is label generation only. It does not join labels to features, build training examples, fit a model, generate forecasts, independently verify rights, or authorize production. Training authorization and production readiness remain false.
