# Global Competition Coverage Architecture

**Status:** In progress — domain contract added; durable persistence and provider rollout remain separate work.

## Product requirement

OMEGAPLUS must be globally addressable across football countries, associations,
divisions, genders, age groups, domestic cups and international competitions.
No fixed country or selected-league allowlist may constrain the platform's
canonical competition model.

Global registration and discovery are not the same as data integration or
prediction eligibility. The product may list and track a competition while
clearly showing that its data or models are incomplete.

## Canonical identity

A competition is identified by the composite key `(sport_id, competition_id)`.
The canonical competition ID is stable and independent of provider IDs,
display names, spelling variants or season labels. Provider IDs are maintained
as explicit crosswalk references scoped by sport and provider.

Domestic competitions carry a country code and country label. International
competitions carry a governing region or area and must not be assigned a
fictional single country. Gender and age group are first-class dimensions;
women's, youth and reserve competitions must not be merged with senior men's
competitions because names happen to match.

Seasons are separate entities and must be attached to a competition identity;
they are not part of the permanent competition identifier.

## Evidence-gated coverage levels

| Level | Minimum evidence | What it permits |
|---|---|---|
| Registered | Valid canonical identity and sport | Admin catalogue visibility |
| Discovered | At least one provider crosswalk | Discovery and source reconciliation |
| Tracked | Fixture and result availability observed | Fixture/result tracking, with visible gaps |
| Integrated | Fixtures/results, verified kickoff and result-availability timestamps, and a rights-review reference | Controlled data integration |
| Research eligible | Integrated evidence plus chronological validation reference | Candidate research for explicitly validated markets |

A market is research eligible only when its identifier is listed in the
competition's validated markets and the central sport-market contract also
allows that exact sport/market pair. Competition-level eligibility never
automatically enables every market. This registry does not grant production
serving approval.

These are evidence states, not subjective quality grades or a ranking of
countries. Incomplete evidence must remain visible.

## Global discovery policy

- Discover competitions across all countries and governing regions returned
  by each authorised provider; do not silently restrict discovery to a preset
  set of European or high-profile leagues.
- Provider catalogue visibility does not prove plan entitlement, fixture
  access, historical depth, statistical completeness or licence rights.
- Record provider, retrieval time, provider identifier and source provenance.
- Reconcile aliases and cross-provider records through reviewed mappings;
  never merge solely on competition name.
- Support separate provider adapters. API-Football is one adapter, not the
  canonical source of truth.
- Use public or already-authorised sources first. Do not incur paid costs or
  accept new licensing terms autonomously.
- Report coverage gaps by country, competition type, gender, age group, season
  and market. Do not imply worldwide completeness when only one provider has
  been queried.

## Operational safeguards

The initial Python registry is a domain contract and collision-safe in-memory
crosswalk. It is not yet the durable production competition database. Durable
storage, admin review workflows, season registry, ingestion scheduling and
provider entitlement checks must be delivered before claiming complete global
coverage.

Football remains the first research-enabled sport. Other sports can use the
same identity boundary, but their feeds, market contracts, settlement rules
and models remain independently gated.
