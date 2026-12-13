# Canonical competition integration in fixture reconciliation

Fixture reconciliation now requires explicit team and competition crosswalks.
Competition identity resolves from (provider, competition_name, country) to a
canonical competition ID. Provider-native competition_id values are not
assumed to share a namespace across sources.

The canonical competition ID, season, UTC match date and canonical home/away
team IDs form the fixture identity key. Unknown labels return
`unresolved_competition_identity`, distinct from a known identity with no
matching fixture (`unmatched`).

Populate and review both crosswalk CSVs before processing real provider data.
Use a controlled country vocabulary. Never infer aliases from similarity.
Tests cover provider-specific IDs and labels, unknown aliases, country mismatch,
team mismatch, ambiguity, home/away reversal, kickoff conflict and date-only
records. Tests have been added but not executed in this environment.
