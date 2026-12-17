# Independent publisher groups for result verification

## Problem

A source allowlist containing two identifiers does not necessarily represent two
independent result publishers. One provider may expose multiple feeds, endpoints,
or branded products. Counting those identifiers as independent can create false
confidence in a reconciled score.

## Policy

`ResultSourceTrustPolicy` accepts an optional
`source_independence_groups` mapping. When supplied, it must map every
trusted source ID to a non-empty operator-reviewed publisher-group ID.

A reconciliation is accepted only when the selected records contain at least
`minimum_independent_sources` distinct source IDs **and** at least that
many distinct publisher groups. Two feeds mapped to the same publisher group
count as one independent publisher and cannot satisfy a two-publisher policy.

The group mapping is included in the consensus fingerprint. Changing the
operator's independence classification therefore changes the evidence digest.

## Operator requirements

- Map feeds, brands, endpoints, and mirrors controlled by the same publisher to
  one group.
- Do not infer corporate ownership or publisher independence from feed names.
- Review and version the mapping using documentary evidence outside this code.
- Keep source authenticity, licensing, coverage, and factual correctness as
  separate gates.
- Use the same group mapping when reproducing or auditing a consensus.

For backward compatibility, omitting the mapping treats each trusted source ID
as its own group. This preserves existing callers but does **not** establish
real-world publisher independence. Before using consensus for training
eligibility, operators should provide an explicit reviewed mapping.

## Limits

This control prevents accidental double-counting only to the extent that the
operator's group mapping is accurate. It does not authenticate a source, prove
legal independence, or verify that two publishers did not syndicate the same
underlying feed. The existing minimum-source requirement remains a governance
setting, not an empirical guarantee of source quality.
