# Source-purpose approval gates

The source registry now distinguishes three independent decisions:

1. **Acquisition enablement** (`enabled`): permits the configured acquisition workflow to access a source.
2. **Model-training approval** (`training_approved`): permits the source to be used in model training after its applicable terms and rights have been reviewed.
3. **Commercial-use approval** (`commercial_approved`): permits commercial use only when the applicable licence/permission review explicitly supports it.

All flags default to `false`. Enabling acquisition does not grant research, training, or commercial rights. Training approval does not imply commercial approval, and commercial approval does not imply training approval.

Use `require_source_permission(source, purpose)` at the boundary where a workflow consumes a source. It fails closed for disabled sources and missing purpose-specific approval. Supported purposes are `acquisition`, `research`, `model_training`, and `commercial_use`.

## Existing source inventory

Football-Data.co.uk and Open-matchday remain in the source inventory. Neither is enabled or approved by this change. Open-matchday's exact provider identity and terms still require verification. Public accessibility alone is not treated as permission.

This gate is an enforcement primitive, not a legal determination. Approval flags must only be changed after recording a documented review of the exact dataset release, terms, attribution obligations, redistribution restrictions, and intended use. No model-training or commercial approval is inferred from a source's display name or licence label.


## Training feature-construction boundary

For canonical v2 historical match records, model-training feature construction
must use `build_approved_v2_feature_dataset`. It requires a registry entry
matching every distinct row-level `source` identifier and calls
`require_source_permission(source, "model_training")` before constructing
features. Missing entries, disabled sources, and sources without explicit
training approval fail closed.

The lower-level `build_v2_feature_dataset` remains available for research
inspection and deterministic unit tests; it is not the governed training
entry point. This wrapper enforces the repository's declared source approval
flags. It does not independently establish that the approval decision is
legally correct, authenticate the provider, or verify the factual accuracy of
upstream records. Those reviews and provenance checks remain prerequisites.


## Model-fitting source-approval boundary

The Over 2.5 logistic candidate fitter requires a row-to-source mapping and
source registry in addition to explicit training authorization. Every training
row must map to exactly one registered source, and every distinct source must
be acquisition-enabled and explicitly approved for model training. Missing,
extra, unregistered, disabled, or unapproved source evidence fails closed.
The row-to-source mapping is included in the candidate training fingerprint.
This checks declared governance metadata; it does not independently verify
provider identity, licence interpretation, factual accuracy, or provenance.


## Expected-goals model-fitting boundary

The governed expected-goals fitter also requires an exact row-to-source mapping
and source registry. Every training record must map to one registered source
that is acquisition-enabled and explicitly approved for model training. Missing,
extra, malformed, unregistered, disabled, or unapproved mappings fail closed.
The mapping is included in the fitted candidate's training fingerprint.
Synthetic test sources validate the enforcement mechanism only; they are not
approved real-world datasets or historical performance evidence.
