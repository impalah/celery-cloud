"""The ECS examples of the documentation (pages_source/examples/ecs) really work.

The pages embed those files with ``literalinclude``: the Celery app is configured
against queues in a simulated AWS (moto) and runs its tasks in a real in-process
worker (memory broker); the JSON files are validated against the shape boto3
expects, without calling AWS.
"""

import importlib
import json
import sys
from pathlib import Path

import boto3
import pytest
from botocore.stub import Stubber
from celery.contrib.testing.worker import start_worker
from celery.signals import worker_ready
from moto import mock_aws

EXAMPLES = Path(__file__).resolve().parents[2] / "pages_source" / "examples"
ECS = EXAMPLES / "ecs"
REGION = "eu-west-1"
MODULES = (
    "celery_app",
    "tasks",
    "merge_existing_options",
    "backlog_publisher",
    "ecs_client",
)


@pytest.fixture(autouse=True)
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("AWS_REGION", REGION)
    monkeypatch.setenv("REMAP_SIGTERM", "SIGQUIT")
    # ECS first: examples/client has a celery_app.py of its own
    monkeypatch.syspath_prepend(str(EXAMPLES / "client"))
    monkeypatch.syspath_prepend(str(ECS))
    with mock_aws():
        yield
    for name in MODULES:
        sys.modules.pop(name, None)


@pytest.fixture
def queues(monkeypatch):
    """The two queues of the example; the long one with too short a visibility."""
    sqs = boto3.client("sqs", region_name=REGION)
    default = sqs.create_queue(
        QueueName="default", Attributes={"VisibilityTimeout": "900"}
    )["QueueUrl"]
    long = sqs.create_queue(QueueName="long", Attributes={"VisibilityTimeout": "3600"})[
        "QueueUrl"
    ]
    monkeypatch.setenv("DEFAULT_QUEUE_URL", default)
    monkeypatch.setenv("LONG_QUEUE_URL", long)
    return default, long


def test_celery_app_is_configured_for_sqs(queues):
    default, long = queues
    celery_app = importlib.import_module("celery_app")
    conf = celery_app.app.conf
    assert conf.broker_url == "sqs://"
    assert conf.broker_transport_options == {
        "region": REGION,
        "wait_time_seconds": 20,
        "predefined_queues": {"default": {"url": default}, "long": {"url": long}},
    }
    assert conf.task_acks_late is True
    assert conf.worker_prefetch_multiplier == 1
    assert conf.worker_soft_shutdown_timeout == 110.0
    assert conf.task_routes == {"tasks.rebuild_report": {"queue": "long"}}


def test_worker_runs_the_tasks_and_warns_about_the_long_queue(
    queues, tmp_path, monkeypatch
):
    celery_app = importlib.import_module("celery_app")
    app = celery_app.app
    # the same app on an in-memory broker: SQS itself is not simulated for kombu
    app.conf.broker_url = "memory://"
    app.conf.result_backend = "cache+memory://"
    app.conf.celery_cloud_heartbeat = {"path": str(tmp_path / "hb"), "interval": 0.2}
    tasks = importlib.import_module("tasks")
    # record what the worker_ready receiver finds (the worker reconfigures logging)
    found: list[list[str]] = []
    real_check = celery_app.check_queue_visibility
    monkeypatch.setattr(
        celery_app,
        "check_queue_visibility",
        lambda app, queues: found.append(real_check(app, queues)),
    )

    with start_worker(
        app,
        pool="solo",
        perform_ping_check=False,
        shutdown_timeout=10,
        queues=["default", "long"],
    ):
        assert tasks.send_invoice.delay(7).get(timeout=10) == "sent"
        assert tasks.send_invoice.delay(7).get(timeout=10) == "already sent"
        report = tasks.rebuild_report.delay("2026-11", 2500, chunk=1000)
        assert report.get(timeout=10) == 2500
        assert (tmp_path / "hb").exists()
        # the `celery worker` command sends worker_ready; the test harness does not
        worker_ready.send(sender=None)

    assert found == [
        [
            "Queue 'long': VisibilityTimeout 3600 s is shorter than its longest task "
            "(14400 s); a running task can be delivered again "
            "(SQS allows up to 43200 s)"
        ]
    ]


def test_rebuild_report_resumes_after_an_interruption(queues):
    importlib.import_module("celery_app")
    tasks = importlib.import_module("tasks")
    tasks.REPORT_PROGRESS["r1"] = 2000  # a previous worker was stopped here
    tasks.REPORTS["r1"] = list(range(2000))
    assert tasks.rebuild_report.run("r1", 2500) == 2500
    assert tasks.REPORTS["r1"] == list(range(2500))  # nothing done twice


def test_merge_keeps_the_options_of_the_project():
    example = importlib.import_module("merge_existing_options")
    url = example.ACCOUNT_URL
    assert example.app.conf.broker_transport_options == {
        "region": "eu-west-1",
        "sts_role_arn": "arn:aws:iam::123456789012:role/billing-queues",
        "wait_time_seconds": 20,
        "predefined_queues": {
            "default": {
                "url": f"{url}/default",
                "backoff_policy": {1: 10, 2: 20, 3: 40},
                "backoff_tasks": ["tasks.send_invoice"],
            },
            "long": {"url": f"{url}/long"},
        },
    }


def test_backlog_publisher_handles_its_event(monkeypatch):
    example = importlib.import_module("backlog_publisher")
    sqs = boto3.client("sqs", region_name=REGION)
    for name, messages in (("default", 12), ("long", 1)):
        url = sqs.create_queue(QueueName=name)["QueueUrl"]
        for i in range(messages):
            sqs.send_message(QueueUrl=url, MessageBody=str(i))
    # moto's account and the example's URLs differ: point the event at moto's queues
    event = json.loads(
        json.dumps(example.EVENT).replace(example.ACCOUNT_URL, url.rsplit("/", 1)[0])
    )
    from celery_cloud import queues as queues_module

    monkeypatch.setattr(
        queues_module, "running_tasks", lambda cluster, service, ecs=None: 3
    )
    out = example.handler(event, None)
    assert out == {
        "published": [
            {"cluster": "platform", "service": "billing-worker", "value": 4.0},
            {"cluster": "platform", "service": "billing-worker-long", "value": 1 / 3},
        ]
    }


def test_client_example_builds_a_plain_celery_client():
    client = importlib.import_module("ecs_client")
    conf = client.app.conf
    assert conf.broker_url == "sqs://"
    assert set(conf.broker_transport_options["predefined_queues"]) == {
        "default",
        "long",
    }
    assert "celery_cloud" not in client.__dict__


RESPONSES = {
    "register_task_definition": {},
    "put_scaling_policy": {"PolicyARN": "arn:aws:autoscaling:eu-west-1:1:policy"},
}


@pytest.mark.parametrize(
    ("service", "operation", "document"),
    [
        ("ecs", "register_task_definition", "task-definition.json"),
        ("application-autoscaling", "put_scaling_policy", "scaling-policy.json"),
    ],
)
def test_json_examples_are_valid_api_requests(service, operation, document):
    params = json.loads((ECS / document).read_text())
    client = boto3.client(service, region_name=REGION)
    with Stubber(client) as stubber:
        # the stubber validates the request against the API model of botocore
        stubber.add_response(operation, RESPONSES[operation], params)
        getattr(client, operation)(**params)
        stubber.assert_no_pending_responses()


def test_task_definition_matches_the_app():
    container = json.loads((ECS / "task-definition.json").read_text())[
        "containerDefinitions"
    ][0]
    env = {e["name"]: e["value"] for e in container["environment"]}
    assert env["REMAP_SIGTERM"] == "SIGQUIT"
    assert container["stopTimeout"] == 120  # shutdown_budget(stop_timeout=120)
    assert container["healthCheck"]["command"][1:5] == [
        "python",
        "-m",
        "celery_cloud.ecs.healthcheck",
        "--file",
    ]
