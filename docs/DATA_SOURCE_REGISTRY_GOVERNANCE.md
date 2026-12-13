# Data-source registry governance

The source registry is an allowlist and review record, not proof that a source's
claims are accurate or that a licence interpretation is legally authoritative.

## Required review before enabling a source

An enabled source must include a precise licence identifier, required
attribution text, an explicit commercial-use decision (true or false), a
redistribution policy, and the date applicable terms were reviewed.

Optional publisher, dataset URL, documentation URL and terms URL fields help
identify the source. URLs are validated as absolute HTTP(S) links. The registry
does not fetch or certify those URLs.

A source with unknown commercial rights must remain disabled. For mixed-licence
datasets, the broad dataset licence is not enough: preserve and review upstream
row-level licences before commercial training or redistribution. A paid feed
must not be treated as commercially reusable merely because it is paid.

## Current source posture

All configured sources remain disabled. OpenLigaDB has an ODbL-1.0 identifier
and a provisional commercial-use note, but its terms-review date is intentionally
unset. The Odds API and World Football Database entries do not yet have a
completed commercial-use and redistribution review. This is deliberate: the
registry loader refuses to enable any source without complete review metadata.

## Release-level evidence still required

This source-level registry does not replace a per-download release manifest.
Before importing a dataset, record its exact release/version, retrieval time,
source URL, SHA-256 checksum, record count, date range, competition coverage,
and the licence/attribution evidence applicable to that release. Do not invent
coverage or checksum values. Keep raw source files immutable and store
normalized data as separate derived artifacts.
