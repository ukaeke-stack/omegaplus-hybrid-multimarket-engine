# Provider adapter bridges

The provider bridge module connects existing strict source parsers to the guarded canonical ingestion coordinator:

- `openfootball_batch_adapter` reads a previously acquired JSONL batch, its immutable acquisition manifest, and a reviewed competition map. It checks the manifest source identity and delegates row validation to the existing OpenFootball canonical adapter.
- `world_football_database_adapter` uses the existing checksum-pinned WFD CSV adapter and canonical v2 conversion.

Typical flow:

1. Load the source registry and select a source entry.
2. Construct the provider adapter with explicit file paths, checksum/commit provenance, competition mapping and timezone-aware retrieval timestamp.
3. Call `ingest_registered_source(source, adapter, output_path)`.
4. Use `purpose="model_training"` or `purpose="commercial_use"` only after the corresponding source approval is documented and enabled.

These bridges are local-file adapters, not remote downloaders. They do not change source approval flags. OpenFootball source-local kickoff times remain date-only; WFD date-only rows remain date-only. Football-Data.co.uk and Open-matchday are intentionally not represented by placeholder adapters: their actual formats and applicable terms must be verified first.
