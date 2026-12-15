# Global-First Competition Coverage Policy

## Objective

OMEGAPLUS is a global football prediction engine. Its data acquisition and evaluation strategy must not be centered on African or Nigerian competitions. International competitions, leading European football and major leagues across the world receive priority; African competitions and Nigeria are included as important later coverage tiers.

## Priority tiers

| Priority | Competition scope | Examples |
|---|---|---|
| P0 | Major international national-team competitions | FIFA World Cup, continental championships, major qualifiers and international tournaments |
| P1 | Major international club competitions | UEFA Champions League, Europa League, Conference League; CONMEBOL Libertadores and Sudamericana; AFC Champions League Elite |
| P2 | Leading European domestic football | Major first divisions and domestic cups in England, Spain, Germany, Italy, France, Portugal, Netherlands and other established European markets |
| P3 | Major football countries outside Europe | Brazil, Argentina, Mexico, United States/Canada, Japan, South Korea, Saudi Arabia and other major markets with verified coverage |
| P4 | Other well-documented first divisions worldwide | Expand according to historical depth and evidence quality |
| P5 | African competitions | CAF competitions and leading African national first divisions |
| P6 | Nigeria | NPFL and other Nigerian competitions when reliable data is available |

## Selection rules

- This is a research and acquisition priority, not a shortcut around data quality.
- Prefer reliable, licensed, multi-season datasets with complete match outcomes and stable team identities.
- Rank sources within each tier by licensing clarity, season depth, completeness, provenance, identity quality and field coverage.
- Do not force a fixed country or competition quota when evidence is missing.
- Do not fill missing odds, xG, lineups, injuries or other fields with invented or synthetic observations.
- Preserve source-level and row-level provenance and report coverage gaps by competition, country, season and field.
- Keep raw acquisition, parsing, normalization, quality approval and training eligibility as separate stages.
- Evaluate model performance across regions and competition tiers, including out-of-time and out-of-competition tests. Do not let a large single-league sample conceal weak global generalization.

## Consequence for implementation

The historical-data inventory, source adapters, coverage reports, fixture pipeline, feature validation and evaluation suites must all support this global-first tiering. Africa and Nigeria remain in scope, but they must not displace higher-priority international and major global competitions when resources are allocated.
