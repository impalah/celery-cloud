"""Configuration of a Celery worker that consumes SQS queues on ECS.

Two functions:

* :func:`sqs_transport_options` merges the SQS options the worker needs into the
  ``broker_transport_options`` the project already has, without overwriting them.
* :func:`configure_sqs_worker` applies those options and the settings that make a
  worker safe on SQS (late acknowledgement, prefetch 1, soft shutdown).

:func:`check_queue_visibility` compares the real ``VisibilityTimeout`` of each queue
with the longest task it runs: with ``predefined_queues`` kombu does not create
the queues nor send a visibility timeout when it receives, so the attribute of
the queue itself (set in the infrastructure) is the one that counts.

Example::

    from celery import Celery
    from celery_cloud.ecs import QueueSpec, configure_sqs_worker

    app = Celery("billing")
    configure_sqs_worker(
        app,
        region="eu-west-1",
        queues={"default": QueueSpec(url="https://sqs.eu-west-1.amazonaws.com/1/default")},
    )
"""

import logging
import os
from collections.abc import Mapping
from typing import Any

from celery import Celery
from celery.app.defaults import DEFAULTS
from pydantic import BaseModel, Field

from celery_cloud.ecs.shutdown import ECS_MAX_STOP_TIMEOUT

logger = logging.getLogger("celery_cloud.ecs")

#: Maximum visibility timeout of an SQS queue (12 hours)
SQS_MAX_VISIBILITY_TIMEOUT = 43_200
#: Maximum long polling wait of SQS
SQS_MAX_WAIT_TIME_SECONDS = 20


class QueueSpec(BaseModel):
    """An SQS queue consumed by the worker."""

    #: URL of the queue (it must exist: the worker does not create it)
    url: str = Field(min_length=1)
    #: Longest run of a task routed to this queue, if known. Only used by
    #: :func:`check_queue_visibility`; the visibility timeout itself is an
    #: attribute of the queue.
    max_task_seconds: int | None = Field(default=None, gt=0)


def sqs_transport_options(
    existing: Mapping[str, Any] | None,
    *,
    region: str,
    queues: Mapping[str, QueueSpec],
    wait_time_seconds: int = SQS_MAX_WAIT_TIME_SECONDS,
) -> dict[str, Any]:
    """Merge the SQS transport options of a worker into the existing ones.

    Nothing that ``existing`` already has is lost: other keys are kept, and the
    queues are merged one by one into ``predefined_queues`` (a queue entry keeps
    its other keys, such as ``backoff_policy``). ``wait_time_seconds`` is only
    set when absent.

    Args:
        existing: The current ``broker_transport_options`` (not modified).
        region: AWS Region of the queues.
        queues: Queue name (as Celery routes to it) to :class:`QueueSpec`.
        wait_time_seconds: Long polling wait, 0-20 seconds.

    Returns:
        dict[str, Any]: The merged options.

    Raises:
        ValueError: ``existing`` has another region, a queue with another URL, or
            ``wait_time_seconds`` is out of range.
    """
    if not 0 <= wait_time_seconds <= SQS_MAX_WAIT_TIME_SECONDS:
        raise ValueError(
            f"wait_time_seconds must be between 0 and {SQS_MAX_WAIT_TIME_SECONDS}, "
            f"got {wait_time_seconds}"
        )
    options = dict(existing or {})
    current_region = options.get("region")
    if current_region not in (None, region):
        raise ValueError(
            f"broker_transport_options already has region {current_region!r}, "
            f"not {region!r}"
        )
    options["region"] = region
    options.setdefault("wait_time_seconds", wait_time_seconds)

    predefined = {
        name: dict(entry)
        for name, entry in (options.get("predefined_queues") or {}).items()
    }
    for name, spec in queues.items():
        entry = predefined.get(name, {})
        current_url = entry.get("url")
        if current_url not in (None, spec.url):
            raise ValueError(
                f"Queue {name!r} is already defined with URL {current_url!r}, "
                f"not {spec.url!r}"
            )
        entry["url"] = spec.url
        predefined[name] = entry
    options["predefined_queues"] = predefined
    return options


def _apply(app: Celery, key: str, value: Any) -> None:
    """Set ``key`` unless the app already holds a non-default value."""
    current = app.conf.get(key)
    if current == value:
        return
    if current != DEFAULTS.get(key):
        logger.warning(
            "Keeping %s=%r set by the application (celery-cloud recommends %r)",
            key,
            current,
            value,
        )
        return
    app.conf[key] = value


def configure_sqs_worker(
    app: Celery,
    *,
    region: str,
    queues: Mapping[str, QueueSpec],
    prefetch: int = 1,
    soft_shutdown_timeout: float | None = None,
    wait_time_seconds: int = SQS_MAX_WAIT_TIME_SECONDS,
) -> None:
    """Configure a Celery app to run as a worker of SQS queues on ECS.

    Sets ``broker_url="sqs://"`` and merges the transport options (see
    :func:`sqs_transport_options`), then the settings that suit SQS: a message is
    acknowledged (deleted) only after its task finishes (``task_acks_late``),
    is given back if the worker process dies (``task_reject_on_worker_lost``),
    and each process reserves one message at a time (``worker_prefetch_multiplier``).

    A setting the application already changed from Celery's default is kept,
    with a warning: the project has the last word.

    Args:
        app: The Celery application.
        region: AWS Region of the queues.
        queues: Queue name to :class:`QueueSpec`.
        prefetch: ``worker_prefetch_multiplier`` (1 for long tasks).
        soft_shutdown_timeout: Seconds the worker waits for running tasks after
            SIGTERM before giving the rest back to the queue. Use
            :func:`~celery_cloud.ecs.shutdown.shutdown_budget`; it needs
            ``REMAP_SIGTERM=SIGQUIT`` in the environment of the container.
        wait_time_seconds: Long polling wait, 0-20 seconds.

    Raises:
        ValueError: The app has a broker other than SQS, or an option conflicts
            (see :func:`sqs_transport_options`), or a value is out of range.
    """
    broker_url = app.conf.broker_url
    if broker_url and not str(broker_url).startswith("sqs://"):
        raise ValueError(
            f"The app already has a broker that is not SQS: {broker_url!r}"
        )
    if prefetch < 1:
        raise ValueError(f"prefetch must be 1 or more, got {prefetch}")
    if soft_shutdown_timeout is not None and not (
        0 < soft_shutdown_timeout < ECS_MAX_STOP_TIMEOUT
    ):
        raise ValueError(
            "soft_shutdown_timeout must be between 0 and the ECS stopTimeout "
            f"({ECS_MAX_STOP_TIMEOUT} s at most), got {soft_shutdown_timeout}"
        )

    if not broker_url:
        app.conf.broker_url = "sqs://"
    app.conf.broker_transport_options = sqs_transport_options(
        app.conf.broker_transport_options,
        region=region,
        queues=queues,
        wait_time_seconds=wait_time_seconds,
    )
    _apply(app, "task_acks_late", True)
    _apply(app, "task_reject_on_worker_lost", True)
    _apply(app, "worker_prefetch_multiplier", prefetch)
    _apply(app, "broker_connection_retry_on_startup", True)

    if soft_shutdown_timeout is not None:
        _apply(app, "worker_soft_shutdown_timeout", float(soft_shutdown_timeout))
        # An idle worker also gives back the messages it has reserved
        _apply(app, "worker_enable_soft_shutdown_on_idle", True)
        if os.environ.get("REMAP_SIGTERM") != "SIGQUIT":
            logger.warning(
                "soft_shutdown_timeout is set but REMAP_SIGTERM is not 'SIGQUIT': "
                "ECS stops the container with SIGTERM, which starts Celery's warm "
                "shutdown (no time limit) instead of the soft one"
            )


def check_queue_visibility(
    app: Celery, queues: Mapping[str, QueueSpec], *, sqs: Any | None = None
) -> list[str]:
    """Compare the visibility timeout of each queue with its longest task.

    A message whose task runs longer than the visibility timeout of its queue
    becomes visible again while the task is still running, and another worker
    runs it a second time. The longest task of a queue is its
    :attr:`QueueSpec.max_task_seconds`, or else the app's ``task_time_limit``.

    Args:
        app: The Celery application.
        queues: Queue name to :class:`QueueSpec`.
        sqs: A boto3 SQS client (a new one by default).

    Returns:
        list[str]: One message per queue at risk (also logged as warnings);
        empty when every queue is fine or nothing is known about the tasks.
    """
    import boto3

    client = sqs if sqs is not None else boto3.client("sqs")
    problems = []
    for name, spec in queues.items():
        longest = spec.max_task_seconds or app.conf.task_time_limit
        if not longest:
            continue
        attributes = client.get_queue_attributes(
            QueueUrl=spec.url, AttributeNames=["VisibilityTimeout"]
        )["Attributes"]
        visibility = int(attributes["VisibilityTimeout"])
        if visibility < longest:
            problems.append(
                f"Queue {name!r}: VisibilityTimeout {visibility} s is shorter than "
                f"its longest task ({int(longest)} s); a running task can be "
                f"delivered again (SQS allows up to {SQS_MAX_VISIBILITY_TIMEOUT} s)"
            )
    for problem in problems:
        logger.warning(problem)
    return problems
