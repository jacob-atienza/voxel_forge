import pytest

from voxel_forge.billing.accounting import Accounting, cost, normalize_usage


def test_nonoverlapping_usage():
    usage = normalize_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "prompt_tokens_details": {"cached_tokens": 20},
            "completion_tokens_details": {"reasoning_tokens": 10},
        },
        "openai",
    )
    assert usage["total_tokens"] == 140
    assert usage["uncached_input_tokens"] == 80
    assert (
        cost(
            usage,
            {"input_per_million": 1, "cached_per_million": 0.5, "output_per_million": 2},
            "openai",
        )
        == 0.00017
    )
    assert cost(usage, {}, "codex") == 0


def test_credit_persistence_and_idempotency(tmp_path):
    path = tmp_path / "ledger.sqlite"
    account = Accounting(path)
    account.reserve("one", "tenant", 10, {"version": "v1"})
    account.reserve("one", "tenant", 10, {"version": "v1"})
    account.settle("one", 4, {"source": "estimate"})
    account.settle("one", 4, {})
    assert [r["credits"] for r in Accounting(path).receipts("one")] == [10, 4, 6]
    with pytest.raises(ValueError):
        account.settle("one", 11, {})
