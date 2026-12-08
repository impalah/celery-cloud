"""Queue metrics for workers that consume SQS: depth, age and backlog per task.

Part of the core (only ``boto3``), so it runs anywhere: inside a worker, in a
sidecar or in a small scheduled Lambda function that publishes the metric the ECS
service scales on. Nothing here knows about accounts or naming conventions: queue
URLs, cluster and service names come from the caller.

* :func:`queue_depth` reads the counters of a queue with ``GetQueueAttributes``
  (immediate). It replaces ``LLEN`` of a Redis broker.
* :func:`oldest_message_age` reads ``ApproximateAgeOfOldestMessage`` from
  CloudWatch (``GetQueueAttributes`` does not return it; the metric lags 1-5 min).
* :func:`backlog_per_task` divides the pending messages of the queues of a service
  by its running tasks: the metric AWS recommends for scaling workers on SQS.
* :func:`publish_backlog` / :func:`publish_backlog_handler` publish it to
  CloudWatch, the second as the handler of a scheduled Lambda function.

Example::

    from celery_cloud.queues import queue_depth

    depth = queue_depth("https://sqs.eu-west-1.amazonaws.com/123456789012/default")
    print(depth.visible, depth.in_flight, depth.delayed)
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from pydantic import BaseModel, Field

#: Default CloudWatch metric name of :func:`publish_backlog`
BACKLOG_METRIC = "BacklogPerTask"


@dataclass(frozen=True)
class QueueDepth:
    """The message counters of an SQS queue (all approximate, as SQS reports them)."""

    #: Messages waiting to be received (``ApproximateNumberOfMessages``)
    visible: int
    #: Messages received and not yet deleted, that is, tasks being run
    #: (``ApproximateNumberOfMessagesNotVisible``)
    in_flight: int
    #: Messages not visible yet because of ``DelaySeconds``
    #: (``ApproximateNumberOfMessagesDelayed``)
    delayed: int

    @property
    def pending(self) -> int:
        """Messages waiting plus messages being processed."""
        return self.visible + self.in_flight


class BacklogTarget(BaseModel):
    """One ECS service whose backlog is published (an item of the handler event)."""

    #: ECS cluster name or ARN
    cluster: str
    #: ECS service name or ARN
    service: str
    #: URLs of the queues the service consumes
    queue_urls: list[str] = Field(min_length=1)
    #: CloudWatch namespace of the metric
    namespace: str
    #: CloudWatch metric name
    metric_name: str = BACKLOG_METRIC
    #: Count messages being processed as backlog
    include_in_flight: bool = True


def _client(name: str, client: Any | None) -> Any:
    return client if client is not None else boto3.client(name)


def queue_name(queue_url: str) -> str:
    """Return the name of a queue from its URL.

    Args:
        queue_url: ``https://sqs.<region>.amazonaws.com/<account>/<name>``.

    Returns:
        str: The last segment of the URL.

    Raises:
        ValueError: The URL has no queue name.
    """
    _, _, rest = queue_url.partition("://")
    segments = rest.rstrip("/").split("/")  # host, account, name
    if len(segments) != 3 or not all(segments):
        raise ValueError(f"Not an SQS queue URL: {queue_url!r}")
    return segments[2]


def queue_depth(queue_url: str, *, sqs: Any | None = None) -> QueueDepth:
    """Read the message counters of a queue.

    Args:
        queue_url: URL of the queue.
        sqs: A boto3 SQS client (a new one by default).

    Returns:
        QueueDepth: Visible, in flight and delayed messages.
    """
    response = _client("sqs", sqs).get_queue_attributes(
        QueueUrl=queue_url,
        AttributeNames=[
            "ApproximateNumberOfMessages",
            "ApproximateNumberOfMessagesNotVisible",
            "ApproximateNumberOfMessagesDelayed",
        ],
    )
    attributes = response.get("Attributes", {})
    return QueueDepth(
        visible=int(attributes.get("ApproximateNumberOfMessages", 0)),
        in_flight=int(attributes.get("ApproximateNumberOfMessagesNotVisible", 0)),
        delayed=int(attributes.get("ApproximateNumberOfMessagesDelayed", 0)),
    )


def oldest_message_age(
    queue: str,
    *,
    cloudwatch: Any | None = None,
    period: int = 60,
    lookback: int = 900,
    now: datetime | None = None,
) -> float | None:
    """Read the age in seconds of the oldest message of a queue from CloudWatch.

    SQS publishes ``ApproximateAgeOfOldestMessage`` every minute or so; the value
    lags a few minutes behind the queue.

    Args:
        queue: Name or URL of the queue.
        cloudwatch: A boto3 CloudWatch client (a new one by default).
        period: Period of the datapoints, in seconds.
        lookback: How far back to look for the latest datapoint, in seconds.
        now: End of the time window (the current time by default; for tests).

    Returns:
        float | None: The latest value, or ``None`` when CloudWatch has no
        datapoint in the window. Never ``0`` by default: a made-up zero would
        silence the alarms built on it.
    """
    name = queue_name(queue) if "://" in queue else queue
    end = now or datetime.now(UTC)
    response = _client("cloudwatch", cloudwatch).get_metric_data(
        MetricDataQueries=[
            {
                "Id": "age",
                "MetricStat": {
                    "Metric": {
                        "Namespace": "AWS/SQS",
                        "MetricName": "ApproximateAgeOfOldestMessage",
                        "Dimensions": [{"Name": "QueueName", "Value": name}],
                    },
                    "Period": period,
                    "Stat": "Maximum",
                },
            }
        ],
        StartTime=end - timedelta(seconds=lookback),
        EndTime=end,
        ScanBy="TimestampDescending",
    )
    for result in response.get("MetricDataResults", []):
        values = result.get("Values") or []
        if values:
            return float(values[0])
    return None


def running_tasks(cluster: str, service: str, *, ecs: Any | None = None) -> int:
    """Return the number of running tasks of an ECS service.

    Args:
        cluster: ECS cluster name or ARN.
        service: ECS service name or ARN.
        ecs: A boto3 ECS client (a new one by default).

    Returns:
        int: ``runningCount`` of the service.

    Raises:
        ValueError: The service does not exist in the cluster.
    """
    response = _client("ecs", ecs).describe_services(
        cluster=cluster, services=[service]
    )
    services = response.get("services") or []
    if not services:
        raise ValueError(f"ECS service {service!r} not found in cluster {cluster!r}")
    return int(services[0].get("runningCount", 0))


def backlog_per_task(
    queue_urls: Sequence[str],
    *,
    cluster: str,
    service: str,
    include_in_flight: bool = True,
    sqs: Any | None = None,
    ecs: Any | None = None,
) -> float:
    """Compute the backlog per task of an ECS service that consumes SQS queues.

    The pending messages of all the queues divided by the running tasks of the
    service. With no task running it returns the whole backlog, so a scaling
    policy sees work waiting and can start the first task.

    Messages in flight count by default: they are tasks still running, and leaving
    them out would let the service scale in (and stop a worker) while long tasks
    are being processed. With ``include_in_flight=True`` choose the scaling target
    above the concurrency of one task (see the ECS autoscaling guide).

    Args:
        queue_urls: URLs of the queues the service consumes.
        cluster: ECS cluster name or ARN.
        service: ECS service name or ARN.
        include_in_flight: Count messages being processed as backlog.
        sqs: A boto3 SQS client (a new one by default).
        ecs: A boto3 ECS client (a new one by default).

    Returns:
        float: Pending messages per running task.

    Raises:
        ValueError: No queue was given, or the service does not exist.
    """
    if not queue_urls:
        raise ValueError("backlog_per_task needs at least one queue URL")
    sqs_client = _client("sqs", sqs)
    total = 0
    for url in queue_urls:
        depth = queue_depth(url, sqs=sqs_client)
        total += depth.pending if include_in_flight else depth.visible
    tasks = running_tasks(cluster, service, ecs=ecs)
    return float(total) / tasks if tasks else float(total)


def publish_backlog(
    namespace: str,
    *,
    cluster: str,
    service: str,
    queue_urls: Sequence[str],
    metric_name: str = BACKLOG_METRIC,
    include_in_flight: bool = True,
    cloudwatch: Any | None = None,
    sqs: Any | None = None,
    ecs: Any | None = None,
) -> float:
    """Compute :func:`backlog_per_task` and publish it to CloudWatch.

    The metric has the dimensions ``ClusterName`` and ``ServiceName`` (the values
    given here), the ones a target tracking policy refers to.

    Args:
        namespace: CloudWatch namespace of the metric.
        cluster: ECS cluster name or ARN.
        service: ECS service name or ARN.
        queue_urls: URLs of the queues the service consumes.
        metric_name: CloudWatch metric name.
        include_in_flight: Count messages being processed as backlog.
        cloudwatch: A boto3 CloudWatch client (a new one by default).
        sqs: A boto3 SQS client (a new one by default).
        ecs: A boto3 ECS client (a new one by default).

    Returns:
        float: The published value.
    """
    value = backlog_per_task(
        queue_urls,
        cluster=cluster,
        service=service,
        include_in_flight=include_in_flight,
        sqs=sqs,
        ecs=ecs,
    )
    _client("cloudwatch", cloudwatch).put_metric_data(
        Namespace=namespace,
        MetricData=[
            {
                "MetricName": metric_name,
                "Dimensions": [
                    {"Name": "ClusterName", "Value": cluster},
                    {"Name": "ServiceName", "Value": service},
                ],
                "Value": value,
                "Unit": "Count",
            }
        ],
    )
    return value


def publish_backlog_handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    """Lambda handler that publishes the backlog of one or more ECS services.

    Schedule it every minute (EventBridge Scheduler) with the services in the
    event, so one function serves every service of the cluster::

        {"targets": [{"cluster": "platform",
                      "service": "billing-worker",
                      "queue_urls": ["https://sqs..."],
                      "namespace": "Platform/Workers"}]}

    A single target can also be given at the top level of the event.

    Args:
        event: The targets, as described above (see :class:`BacklogTarget`).
        context: The Lambda context (unused).

    Returns:
        dict[str, Any]: ``{"published": [{"cluster", "service", "value"}...]}``.

    Raises:
        pydantic.ValidationError: The event does not describe valid targets.
    """
    raw_targets = event["targets"] if "targets" in event else [event]
    targets = [BacklogTarget.model_validate(item) for item in raw_targets]
    sqs, ecs, cloudwatch = (boto3.client(n) for n in ("sqs", "ecs", "cloudwatch"))
    published = []
    for target in targets:
        value = publish_backlog(
            target.namespace,
            cluster=target.cluster,
            service=target.service,
            queue_urls=target.queue_urls,
            metric_name=target.metric_name,
            include_in_flight=target.include_in_flight,
            cloudwatch=cloudwatch,
            sqs=sqs,
            ecs=ecs,
        )
        published.append(
            {"cluster": target.cluster, "service": target.service, "value": value}
        )
    return {"published": published}


__all__ = [
    "BACKLOG_METRIC",
    "BacklogTarget",
    "QueueDepth",
    "backlog_per_task",
    "oldest_message_age",
    "publish_backlog",
    "publish_backlog_handler",
    "queue_depth",
    "queue_name",
    "running_tasks",
]
