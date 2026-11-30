import pytest

from patchwork_lab.paired_stats import summarize_checks


def test_signed_savings_use_every_layout_once():
    rows = [(5, 9), (10, 10), (8, 7), (10, 9)]
    result = summarize_checks(iter(rows))
    assert result["layouts"] == 4
    assert (result["guarded_checks"], result["halving_checks"]) == (33, 35)
    assert (result["total_saved"], result["mean_saved"]) == (2, 0.5)
    assert (result["fewer"], result["equal"], result["more"]) == (1, 1, 2)
    assert result["delta_histogram"] == {"-1": 2, "0": 1, "4": 1}
    # For these four equally weighted observations the exact bootstrap
    # percentiles are -1 and 2.75, also attained with the recorded random seed.
    assert (result["interval"]["lower"], result["interval"]["upper"]) == (-1, 2.75)
    assert summarize_checks(rows) == result


def test_shared_layout_difficulty_cancels_in_the_paired_interval():
    result = summarize_checks([(6, 7), (2, 3), (9, 10), (4, 5)])
    assert result["interval"]["lower"] == result["mean_saved"] == result["interval"]["upper"] == 1
    assert result["interval"]["replicates"] == 10_000


@pytest.mark.parametrize("rows", [[], [(-1, 4)], [(4, 2.5)], [(True, 1)]])
def test_invalid_costs_do_not_enter_the_comparison(rows):
    with pytest.raises(ValueError):
        summarize_checks(rows)
