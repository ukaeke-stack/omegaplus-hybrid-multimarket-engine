# Source–competition registry consistency

The competition inventory and source-coverage registry intentionally store the
same relationship from opposite directions:

- A competition lists the source IDs declared to cover it.
- A source lists the competition IDs it declares to cover.

The validator `validate_source_competition_links` requires these declarations
to agree exactly. It rejects unknown source IDs, one-sided mappings, and keys
that disagree with the record identity. This prevents stale or contradictory
coverage declarations from entering downstream coverage reports.

This check is deliberately narrow. It does **not** verify source evidence URLs,
the contents of an archive, season completeness, data quality, licence terms,
or commercial training rights. A consistent mapping remains only a registry
declaration. Rights state remains an independent gate.
