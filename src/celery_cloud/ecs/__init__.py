"""Toolkit for long-running Celery workers on ECS with an SQS broker (extra ``ecs``).

Install it with ``pip install "celery-cloud[ecs]"``. It only adds what a plain
Celery worker lacks on ECS and SQS; the application, its queues and its tasks stay
ordinary Celery code:

* :func:`configure_sqs_worker`: merged SQS transport options and safe settings.
* :func:`check_queue_visibility`: visibility timeout of the queues against the
  longest tasks.
* :func:`install_heartbeat` and ``python -m celery_cloud.ecs.healthcheck``: the
  container health check (``celery inspect ping`` does not work with SQS).
* :func:`shutdown_budget`: the soft shutdown that fits in the ECS ``stopTimeout``.

The queue metrics for autoscaling (backlog per task) are in
:mod:`celery_cloud.queues`, which only needs the core.

Everything logs with the standard :mod:`logging` module (logger
``celery_cloud.ecs``), so each project routes it to its own handlers.
"""

from celery_cloud._extras import require

require("ecs", "celery", "kombu")

from celery_cloud.ecs.config import (  # noqa: E402
    QueueSpec,
    check_queue_visibility,
    configure_sqs_worker,
    sqs_transport_options,
)
from celery_cloud.ecs.heartbeat import HeartbeatStep, install_heartbeat  # noqa: E402
from celery_cloud.ecs.shutdown import (  # noqa: E402
    ECS_MAX_STOP_TIMEOUT,
    SHUTDOWN_ENVIRONMENT,
    shutdown_budget,
)

__all__ = [
    "ECS_MAX_STOP_TIMEOUT",
    "SHUTDOWN_ENVIRONMENT",
    "HeartbeatStep",
    "QueueSpec",
    "check_queue_visibility",
    "configure_sqs_worker",
    "install_heartbeat",
    "shutdown_budget",
    "sqs_transport_options",
]
