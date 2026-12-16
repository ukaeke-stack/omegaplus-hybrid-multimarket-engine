# Observed source-to-inventory reconciliation

The source-observation audit reports exact source IDs and exact competition labels seen in parsed rows. The reconciliation module joins those observations to the global competition inventory only through an explicit, reviewed mapping registry. Each mapping requires a source ID, exact observed label, inventory competition ID, and a review reference.

Unmapped source/label pairs remain visible as unmapped observations. Inventory entries with no mapped rows are reported as gaps; a mapped row count is not a claim of complete coverage.

The reconciliation report preserves source coverage state and rights state as separate fields. It does not modify either registry, upgrade inventory coverage stages, infer seasons, certify completeness, or approve training. The example mapping file is intentionally empty until individual mappings have been reviewed against source evidence.

## Command-line report

After producing a source-observation audit JSON, run the explicit reconciliation command with the reviewed inventory, source registry, source-coverage registry, and mapping registry:

```bash
omegaplus-reconcile-observations \\
  --observations build/source-observation-audit.json \\
  --inventory config/competition_inventory.global.json \\
  --coverage config/source_competition_coverage.example.json \\
  --sources config/data_sources.example.json \\
  --mappings config/source_observation_competition_mapping.example.json \\
  --output build/observation-inventory-reconciliation.json
```

The command fails closed for unknown source or competition IDs and malformed registries. Valid source/label pairs without an explicit mapping remain visible as unmapped observations. It does not change the registries. Replace the example paths with the reviewed production registry paths used in the deployment environment.

## Prioritized coverage gaps

The report now groups inventory observations by the priority tier already assigned in the reviewed inventory. It also lists up to ten highest-priority competitions with no mapped source observations, ordered by the inventory priority value and then competition name. This is a work-queue aid only: it does not change priorities, establish source availability, or imply that a competition should be added to a source. Unmapped source labels remain separate from inventory gaps until explicitly reviewed and mapped.
