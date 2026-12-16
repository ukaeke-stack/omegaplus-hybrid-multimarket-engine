# Independent result source policy

A distinct source ID does not necessarily represent an independent result
provider. Two API products, mirrors, or branded services may redistribute the
same underlying data feed. Counting those aliases as separate votes would
create false consensus.

## Required configuration

`ResultSourceTrustPolicy` requires an explicit
`source_independence_groups` mapping for every trusted source ID. The group
identifier represents the independently operated upstream provider or feed
owner, not the product name or API hostname.

Example:

```python
policy = ResultSourceTrustPolicy(
    trusted_source_ids=frozenset({"provider-a", "provider-b", "provider-a-mirror"}),
    source_independence_groups={
        "provider-a": "upstream-owner-a",
        "provider-a-mirror": "upstream-owner-a",
        "provider-b": "upstream-owner-b",
    },
)
```

The two aliases for upstream owner A cannot both count toward consensus.
Reconciliation rejects multiple source IDs assigned to the same group and
requires the configured minimum number of distinct groups. The mapping is
included in the consensus fingerprint and returned as
`VerifiedResultConsensus.independence_group_ids`.

## Operational requirement

Group assignments are operator-reviewed trust configuration. Do not assume
that different brand names, endpoints, API keys, or source IDs imply
independence. Confirm ownership, upstream data licensing/redistribution
relationships, and whether feeds share a common source. If independence cannot
be established, group the sources together or do not use them for consensus.

This control reduces alias double-counting; it does not prove that independent
providers are factually correct, and it does not replace authenticated
acquisition, reviewed fixture identity, or score reconciliation.
