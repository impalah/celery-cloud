"""Stopping a worker within the ``stopTimeout`` of an ECS task.

ECS stops a container with ``SIGTERM`` and kills it with ``SIGKILL`` when the
``stopTimeout`` of the container definition expires (120 s at most). Celery's
default reaction to ``SIGTERM`` is the *warm* shutdown, which waits for the running
tasks with no time limit: a long task is killed by ``SIGKILL`` halfway and its
message only comes back when the visibility timeout of the queue expires.

Celery 5.5 added the *soft* shutdown: with ``REMAP_SIGTERM=SIGQUIT`` in the
environment, ``SIGTERM`` starts a cold shutdown that first waits
``worker_soft_shutdown_timeout`` seconds for the running tasks, then gives the
unfinished ones back to the queue (kombu makes the SQS message visible again
after ``wait_time_seconds``) and exits before ``SIGKILL``.

A task longer than the budget is interrupted and runs again from the start in
another worker: tasks must be idempotent or able to resume.

Example::

    from celery_cloud.ecs import configure_sqs_worker, shutdown_budget

    configure_sqs_worker(app, region=..., queues=...,
                         soft_shutdown_timeout=shutdown_budget(stop_timeout=120))
"""

#: Maximum ``stopTimeout`` of an ECS container, in seconds
ECS_MAX_STOP_TIMEOUT = 120

#: Environment the worker container needs for the soft shutdown on ``SIGTERM``
SHUTDOWN_ENVIRONMENT = {"REMAP_SIGTERM": "SIGQUIT"}


def shutdown_budget(stop_timeout: int = 30, margin: int = 10) -> float:
    """Seconds the worker may wait for running tasks after ``SIGTERM``.

    The ``stopTimeout`` of the container minus a margin for giving the messages
    back and closing the connections before ECS sends ``SIGKILL``.

    Args:
        stop_timeout: ``stopTimeout`` of the container definition (ECS default 30).
        margin: Seconds kept for the cold shutdown itself.

    Returns:
        float: The value for ``worker_soft_shutdown_timeout``.

    Raises:
        ValueError: ``stop_timeout`` is out of the ECS range or the margin leaves
            no time.
    """
    if not 0 < stop_timeout <= ECS_MAX_STOP_TIMEOUT:
        raise ValueError(
            f"stop_timeout must be between 1 and {ECS_MAX_STOP_TIMEOUT} seconds, "
            f"got {stop_timeout}"
        )
    if not 0 <= margin < stop_timeout:
        raise ValueError(
            f"margin must be between 0 and stop_timeout ({stop_timeout}), got {margin}"
        )
    return float(stop_timeout - margin)
