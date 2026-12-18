import pytest

from omegaplus_engine.learning.temporal_block_sensitivity import (
    analyze_temporal_block_length_sensitivity,
)


def paired_losses():
    ids = [f"round-{index}" for index in range(8)]
    earlier = {key: [0.20, 0.40] for key in ids}
    later = {
        key: [0.30 + index * 0.005, 0.50 + index * 0.005]
        for index, key in enumerate(ids)
    }
    return ids, earlier, later


def test_sensitivity_is_reproducible_and_reports_each_length():
    ids, earlier, later = paired_losses()
    first = analyze_temporal_block_length_sensitivity(
        earlier, later, ids, block_lengths=[4, 2, 3], replicates=200, seed=71
    )
    second = analyze_temporal_block_length_sensitivity(
        earlier, later, ids, block_lengths=[3, 4, 2], replicates=200, seed=71
    )
    assert first == second
    assert [item["block_length"] for item in first] == [2, 3, 4]
    assert all(item["replicates"] == 200 for item in first)
    assert all(item["lower_95"] <= item["upper_95"] for item in first)


@pytest.mark.parametrize(
    ("lengths", "message"),
    [
        ([2], "at least two"),
        ([2, 2], "unique"),
        ([True, 3], "integers"),
        ([1, 3], "from 2 through"),
        ([2, 9], "from 2 through"),
    ],
)
def test_rejects_invalid_block_length_candidates(lengths, message):
    ids, earlier, later = paired_losses()
    with pytest.raises(ValueError, match=message):
        analyze_temporal_block_length_sensitivity(
            earlier, later, ids, block_lengths=lengths, replicates=50, seed=5
        )


def test_rejects_invalid_seed_and_replicate_count():
    ids, earlier, later = paired_losses()
    with pytest.raises(ValueError, match="seed"):
        analyze_temporal_block_length_sensitivity(
            earlier, later, ids, block_lengths=[2, 3], replicates=50, seed=True
        )
    with pytest.raises(ValueError, match="replicates"):
        analyze_temporal_block_length_sensitivity(
            earlier, later, ids, block_lengths=[2, 3], replicates=0, seed=5
        )
