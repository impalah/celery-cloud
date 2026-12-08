"""celery_cloud.queues: queue depth, age and backlog per task (core, boto3 only)."""

from datetime import UTC, datetime, timedelta

import boto3
import pytest
from botocore.stub import Stubber
from moto import mock_aws
from pydantic import ValidationError

from celery_cloud import queues
from celery_cloud.queues import (
    QueueDepth,
    backlog_per_task,
    oldest_message_age,
    publish_backlog,
    publish_backlog_handler,
    queue_depth,
    queue_name,
    running_tasks,
)

REGION = "eu-west-1"
CLUSTER = "platform"
SERVICE = "billing-worker"


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    with mock_aws():
        yield


@pytest.fixture
def sqs(aws):
    return boto3.client("sqs", region_name=REGION)


def make_queue(sqs, name: str, *, visible: int = 0, in_flight: int = 0) -> str:
    url = sqs.create_queue(QueueName=name)["QueueUrl"]
    for i in range(visible + in_flight):
        sqs.send_message(QueueUrl=url, MessageBody=f"m{i}")
    if in_flight:
        sqs.receive_message(
            QueueUrl=url, MaxNumberOfMessages=in_flight, VisibilityTimeout=300
        )
    return url


def ecs_stub(running: int | None):
    """An ECS client answering DescribeServices with ``running`` tasks."""
    client = boto3.client("ecs", region_name=REGION)
    stubber = Stubber(client)
    services = (
        [] if running is None else [{"serviceName": SERVICE, "runningCount": running}]
    )
    stubber.add_response(
        "describe_services",
        {"services": services, "failures": []},
        {"cluster": CLUSTER, "services": [SERVICE]},
    )
    stubber.activate()
    return client, stubber


# -- queue_name ----------------------------------------------------------------


def test_queue_name_from_url():
    url = "https://sqs.eu-west-1.amazonaws.com/123456789012/default"
    assert queue_name(url) == "default"
    assert queue_name(url + "/") == "default"


@pytest.mark.parametrize(
    "url", ["default", "https://sqs.eu-west-1.amazonaws.com/default", "https://a//b"]
)
def test_queue_name_rejects_what_is_not_a_queue_url(url):
    with pytest.raises(ValueError) as exc:
        queue_name(url)
    assert str(exc.value) == f"Not an SQS queue URL: {url!r}"


# -- queue_depth ---------------------------------------------------------------


def test_queue_depth_of_an_empty_queue(sqs):
    url = make_queue(sqs, "empty")
    assert queue_depth(url, sqs=sqs) == QueueDepth(visible=0, in_flight=0, delayed=0)


def test_queue_depth_counts_visible_in_flight_and_delayed(sqs):
    url = make_queue(sqs, "busy", visible=3, in_flight=2)
    sqs.send_message(QueueUrl=url, MessageBody="later", DelaySeconds=600)
    depth = queue_depth(url, sqs=sqs)
    assert depth == QueueDepth(visible=3, in_flight=2, delayed=1)
    assert depth.pending == 5


def test_queue_depth_creates_its_own_client(sqs):
    url = make_queue(sqs, "own-client", visible=1)
    assert queue_depth(url).visible == 1


# -- oldest_message_age --------------------------------------------------------


def test_oldest_message_age_is_none_without_datapoints(aws):
    assert oldest_message_age("default") is None


def test_oldest_message_age_reads_the_latest_datapoint(aws):
    cloudwatch = boto3.client("cloudwatch", region_name=REGION)
    now = datetime.now(UTC)
    for minutes_ago, value in ((3, 40.0), (1, 95.0)):
        cloudwatch.put_metric_data(
            Namespace="AWS/SQS",
            MetricData=[
                {
                    "MetricName": "ApproximateAgeOfOldestMessage",
                    "Dimensions": [{"Name": "QueueName", "Value": "default"}],
                    "Timestamp": now - timedelta(minutes=minutes_ago),
                    "Value": value,
                }
            ],
        )
    url = "https://sqs.eu-west-1.amazonaws.com/123456789012/default"
    assert oldest_message_age(url, cloudwatch=cloudwatch, now=now) == 95.0


def test_oldest_message_age_query():
    client = boto3.client("cloudwatch", region_name=REGION)
    now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    with Stubber(client) as stubber:
        stubber.add_response(
            "get_metric_data",
            {"MetricDataResults": [{"Id": "age", "Values": []}]},
            {
                "MetricDataQueries": [
                    {
                        "Id": "age",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/SQS",
                                "MetricName": "ApproximateAgeOfOldestMessage",
                                "Dimensions": [{"Name": "QueueName", "Value": "q"}],
                            },
                            "Period": 120,
                            "Stat": "Maximum",
                        },
                    }
                ],
                "StartTime": now - timedelta(seconds=600),
                "EndTime": now,
                "ScanBy": "TimestampDescending",
            },
        )
        assert (
            oldest_message_age(
                "q", cloudwatch=client, period=120, lookback=600, now=now
            )
            is None
        )


# -- running_tasks / backlog_per_task -----------------------------------------


def test_running_tasks():
    ecs, stubber = ecs_stub(3)
    assert running_tasks(CLUSTER, SERVICE, ecs=ecs) == 3
    stubber.assert_no_pending_responses()


def test_running_tasks_of_a_missing_service():
    ecs, _ = ecs_stub(None)
    with pytest.raises(ValueError) as exc:
        running_tasks(CLUSTER, SERVICE, ecs=ecs)
    assert (
        str(exc.value) == "ECS service 'billing-worker' not found in cluster 'platform'"
    )


def test_backlog_per_task_adds_queues_and_divides_by_tasks(sqs):
    a = make_queue(sqs, "a", visible=4, in_flight=2)
    b = make_queue(sqs, "b", visible=2)
    ecs, _ = ecs_stub(4)
    value = backlog_per_task([a, b], cluster=CLUSTER, service=SERVICE, sqs=sqs, ecs=ecs)
    assert value == 2.0  # (4 + 2 + 2) / 4


def test_backlog_per_task_without_in_flight(sqs):
    a = make_queue(sqs, "a", visible=3, in_flight=3)
    ecs, _ = ecs_stub(2)
    value = backlog_per_task(
        [a], cluster=CLUSTER, service=SERVICE, include_in_flight=False, sqs=sqs, ecs=ecs
    )
    assert value == 1.5


def test_backlog_per_task_with_no_task_running_is_the_whole_backlog(sqs):
    a = make_queue(sqs, "a", visible=5)
    ecs, _ = ecs_stub(0)
    assert (
        backlog_per_task([a], cluster=CLUSTER, service=SERVICE, sqs=sqs, ecs=ecs) == 5.0
    )


def test_backlog_per_task_needs_a_queue():
    with pytest.raises(ValueError) as exc:
        backlog_per_task([], cluster=CLUSTER, service=SERVICE)
    assert str(exc.value) == "backlog_per_task needs at least one queue URL"


# -- publish_backlog / handler -------------------------------------------------


def published(cloudwatch, namespace: str = "Platform/Workers") -> list[dict]:
    return cloudwatch.list_metrics(Namespace=namespace)["Metrics"]


def test_publish_backlog_puts_the_metric_with_the_service_dimensions(sqs):
    cloudwatch = boto3.client("cloudwatch", region_name=REGION)
    url = make_queue(sqs, "a", visible=6)
    ecs, _ = ecs_stub(3)
    value = publish_backlog(
        "Platform/Workers",
        cluster=CLUSTER,
        service=SERVICE,
        queue_urls=[url],
        cloudwatch=cloudwatch,
        sqs=sqs,
        ecs=ecs,
    )
    assert value == 2.0
    [metric] = published(cloudwatch)
    assert metric["MetricName"] == "BacklogPerTask"
    assert sorted(metric["Dimensions"], key=lambda d: d["Name"]) == [
        {"Name": "ClusterName", "Value": CLUSTER},
        {"Name": "ServiceName", "Value": SERVICE},
    ]


def test_handler_publishes_every_target(sqs, monkeypatch):
    a = make_queue(sqs, "a", visible=4)
    b = make_queue(sqs, "b", visible=1)
    counts = {"one": 2, "two": 0}
    monkeypatch.setattr(
        queues, "running_tasks", lambda cluster, service, ecs=None: counts[service]
    )
    event = {
        "targets": [
            {"cluster": CLUSTER, "service": "one", "queue_urls": [a], "namespace": "P"},
            {
                "cluster": CLUSTER,
                "service": "two",
                "queue_urls": [b],
                "namespace": "P",
                "metric_name": "Backlog",
            },
        ]
    }
    out = publish_backlog_handler(event, None)
    assert out == {
        "published": [
            {"cluster": CLUSTER, "service": "one", "value": 2.0},
            {"cluster": CLUSTER, "service": "two", "value": 1.0},
        ]
    }
    names = {m["MetricName"] for m in published(boto3.client("cloudwatch"), "P")}
    assert names == {"BacklogPerTask", "Backlog"}


def test_handler_accepts_a_single_target_at_the_top_level(sqs, monkeypatch):
    a = make_queue(sqs, "a", visible=3)
    monkeypatch.setattr(queues, "running_tasks", lambda cluster, service, ecs=None: 1)
    event = {
        "cluster": CLUSTER,
        "service": SERVICE,
        "queue_urls": [a],
        "namespace": "P",
    }
    assert publish_backlog_handler(event, None)["published"][0]["value"] == 3.0


def test_handler_rejects_a_target_without_queues(aws):
    event = {"cluster": CLUSTER, "service": SERVICE, "queue_urls": [], "namespace": "P"}
    with pytest.raises(ValidationError):
        publish_backlog_handler(event, None)
