# Observed source-to-inventory reconciliation

The source-observation audit reports exact source IDs and exact competition labels seen in parsed rows. The reconciliation module joins those observations to the global competition inventory only through an explicit, reviewed mapping registry. Each mapping requires a source ID, exact observed label, inventory competition ID, and a review reference.

Unmapped source/label pairs remain visible as unmapped observations. Inventory entries with no mapped rows are reported as gaps; a mapped row count is not a claim of complete coverage.

The reconciliation report preserves source coverage state and rights state as separate fields. It does not modify either registry, upgrade inventory coverage stages, infer seasons, certify completeness, or approve training. The example mapping file is intentionally empty until individual mappings have been reviewed against source evidence.
