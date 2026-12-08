"""celery_cloud.ecs.shutdown: the soft shutdown budget."""

import pytest

from celery_cloud.ecs import SHUTDOWN_ENVIRONMENT, shutdown_budget


def test_budget_is_the_stop_timeout_minus_the_margin():
    assert shutdown_budget() == 20.0
    assert shutdown_budget(stop_timeout=120) == 110.0
    assert shutdown_budget(stop_timeout=60, margin=0) == 60.0


@pytest.mark.parametrize("stop_timeout", [0, 121])
def test_budget_refuses_a_stop_timeout_out_of_range(stop_timeout):
    with pytest.raises(ValueError) as exc:
        shutdown_budget(stop_timeout)
    assert str(exc.value) == (
        f"stop_timeout must be between 1 and 120 seconds, got {stop_timeout}"
    )


@pytest.mark.parametrize("margin", [-1, 30])
def test_budget_refuses_a_margin_that_leaves_no_time(margin):
    with pytest.raises(ValueError) as exc:
        shutdown_budget(30, margin)
    assert (
        str(exc.value)
        == f"margin must be between 0 and stop_timeout (30), got {margin}"
    )


def test_environment_remaps_sigterm():
    assert SHUTDOWN_ENVIRONMENT == {"REMAP_SIGTERM": "SIGQUIT"}
