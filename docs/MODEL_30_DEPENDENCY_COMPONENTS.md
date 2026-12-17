# MODEL-30 — Conservative dependency components

## Purpose

Build connected components over holdout fixtures using declared shared-dependency keys: home team, away team, competition-season, and time block. Any shared key joins two fixtures; transitive closure joins all fixtures connected through chains of shared keys. These components can be supplied as cluster assignments to MODEL-29.

## Why conservative closure

A fixture can share a team with a different competition-season block, or share a time block with otherwise unrelated fixtures. Treating the original competition-season labels as independent would ignore those cross-boundary links. Connected components avoid splitting fixtures linked by any declared dependency key.

## Failure mode is informative

Transitive closure may create a giant component or one component for the entire dataset. In that case, the data do not support a large number of independent clusters under this dependency definition. Do not manually split the component to meet a minimum cluster count. Collect more independent seasons/competitions or adopt a separately justified dependence model.

## Limitations

The input keys are caller-supplied; this code cannot verify team identity resolution, competition metadata, time-block definitions, or completeness of shared shocks. It cannot prove independence between resulting components. Dependence through coaches, weather, referees, common calendar effects, or unrecorded entities may remain. Components are a conservative grouping heuristic, not a proof of valid inferential assumptions.

This utility only builds a fingerprinted mapping. It does not evaluate predictions, train models, select champions, activate forecasting, or authorize deployment.
