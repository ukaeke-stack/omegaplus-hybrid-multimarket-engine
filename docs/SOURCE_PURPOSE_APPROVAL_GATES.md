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
