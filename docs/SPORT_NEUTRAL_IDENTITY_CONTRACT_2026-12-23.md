# Sport-neutral identity contract — 2026-12-23

## Scope

This increment adds a sport-scoped identity boundary for canonical entities and provider-side identifiers. It is a domain contract only; it does not migrate existing SQLite schemas, change ingestion, or activate additional sports.

## Identity model

- Canonical identities are keyed by sport, entity type, and canonical identifier.
- Provider references are keyed by provider, sport, entity type, provider namespace, and external identifier.
- Provider namespaces are explicit so identical provider IDs in separate provider namespaces do not silently collide.
- A mapping can only connect identities with the same sport and entity type.
- Mapping version is retained as part of the mapping key so future remapping can be audited without conflating versions.
- Supported entity types are event, competition, participant, season, and venue.
- Sport IDs must resolve through the explicit sport catalogue; unknown sports fail closed.

## Safety properties and limitations

The contracts prevent cross-sport and cross-entity-type mapping at this boundary. They do not yet enforce uniqueness in a persistent mapping database, prove provider ownership of an identifier, or reconcile ambiguous entities. Those require a separately designed append-only mapping store, evidence and review lifecycle, and migration plan.

Existing fixture/match stores remain football-shaped and currently lack a mandatory sport_id column. They were intentionally not altered in this increment: retrofitting a required key into append-only stores needs an explicit migration and compatibility audit rather than a silent default to football.

## Verification

- New tests cover sport-scoped canonical identity, provider namespace separation, cross-sport and cross-type mapping rejection, mapping provenance, invalid identifiers, unknown sports and unsupported entity types.
- Focused identity/catalogue/market-binding suite: 45 passed.
- Full repository test suite passed locally after the changes.
- Python CI and MODEL-12 readiness workflows were queued for the new branch head at the time this document was written. A successful readiness workflow is an audit execution result, not evidence that WFD records became training-eligible.

## Next engineering work

1. Audit and classify all existing match/fixture, competition, participant, provider and settlement schemas for sport scoping.
2. Design a versioned mapping store with append-only observations, reviewer provenance, collision quarantine and deterministic resolution.
3. Plan backward-compatible migration of existing football-only records without inventing sport assignments.
4. Add cross-sport settlement and provider contract tests before any second sport can be enabled.
