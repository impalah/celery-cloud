"""celery_cloud.ecs.config: SQS transport options and worker settings."""

import logging

import boto3
import pytest
from celery import Celery
from moto import mock_aws
from pydantic import ValidationError

from celery_cloud.ecs import (
    QueueSpec,
    check_queue_visibility,
    configure_sqs_worker,
    sqs_transport_options,
)

REGION = "eu-west-1"
URL = "https://sqs.eu-west-1.amazonaws.com/123456789012/default"
LONG_URL = "https://sqs.eu-west-1.amazonaws.com/123456789012/long"
QUEUES = {"default": QueueSpec(url=URL)}


# -- QueueSpec -----------------------------------------------------------------


def test_queue_spec_rejects_empty_url_and_non_positive_duration():
    with pytest.raises(ValidationError):
        QueueSpec(url="")
    with pytest.raises(ValidationError):
        QueueSpec(url=URL, max_task_seconds=0)


# -- sqs_transport_options -----------------------------------------------------


def test_options_from_nothing():
    assert sqs_transport_options(None, region=REGION, queues=QUEUES) == {
        "region": REGION,
        "wait_time_seconds": 20,
        "predefined_queues": {"default": {"url": URL}},
    }


def test_options_keep_what_exists_and_merge_queue_by_queue():
    existing = {
        "region": REGION,
        "visibility_timeout": 7200,
        "wait_time_seconds": 5,
        "predefined_queues": {
            "default": {"url": URL, "backoff_policy": {1: 10}},
            "other": {"url": "https://sqs.eu-west-1.amazonaws.com/1/other"},
        },
    }
    merged = sqs_transport_options(
        existing,
        region=REGION,
        queues={**QUEUES, "long": QueueSpec(url=LONG_URL)},
    )
    assert merged == {
        "region": REGION,
        "visibility_timeout": 7200,
        "wait_time_seconds": 5,
        "predefined_queues": {
            "default": {"url": URL, "backoff_policy": {1: 10}},
            "other": {"url": "https://sqs.eu-west-1.amazonaws.com/1/other"},
            "long": {"url": LONG_URL},
        },
    }
    # the input is not modified
    assert "long" not in existing["predefined_queues"]


def test_options_refuse_another_region():
    with pytest.raises(ValueError) as exc:
        sqs_transport_options({"region": "us-east-1"}, region=REGION, queues=QUEUES)
    assert str(exc.value) == (
        "broker_transport_options already has region 'us-east-1', not 'eu-west-1'"
    )


def test_options_refuse_a_queue_with_another_url():
    existing = {"predefined_queues": {"default": {"url": LONG_URL}}}
    with pytest.raises(ValueError) as exc:
        sqs_transport_options(existing, region=REGION, queues=QUEUES)
    assert str(exc.value) == (
        f"Queue 'default' is already defined with URL {LONG_URL!r}, not {URL!r}"
    )


@pytest.mark.parametrize("wait", [-1, 21])
def test_options_refuse_a_wait_out_of_range(wait):
    with pytest.raises(ValueError) as exc:
        sqs_transport_options(
            None, region=REGION, queues=QUEUES, wait_time_seconds=wait
        )
    assert str(exc.value) == f"wait_time_seconds must be between 0 and 20, got {wait}"


# -- configure_sqs_worker ------------------------------------------------------


def test_configure_a_new_app(monkeypatch):
    monkeypatch.setenv("REMAP_SIGTERM", "SIGQUIT")
    app = Celery("t")
    configure_sqs_worker(app, region=REGION, queues=QUEUES, soft_shutdown_timeout=50)
    conf = app.conf
    assert conf.broker_url == "sqs://"
    assert conf.broker_transport_options["predefined_queues"] == {
        "default": {"url": URL}
    }
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.worker_prefetch_multiplier == 1
    assert conf.broker_connection_retry_on_startup is True
    assert conf.worker_soft_shutdown_timeout == 50.0
    assert conf.worker_enable_soft_shutdown_on_idle is True


def test_configure_without_soft_shutdown_leaves_celery_defaults():
    app = Celery("t")
    configure_sqs_worker(app, region=REGION, queues=QUEUES, prefetch=2)
    assert app.conf.worker_prefetch_multiplier == 2
    assert app.conf.worker_soft_shutdown_timeout == 0.0
    assert app.conf.worker_enable_soft_shutdown_on_idle is False


def test_configure_keeps_values_the_app_changed(caplog):
    app = Celery("t", broker="sqs://")
    app.conf.worker_prefetch_multiplier = 8
    app.conf.task_acks_late = True  # same as recommended: no warning
    with caplog.at_level(logging.WARNING, logger="celery_cloud.ecs"):
        configure_sqs_worker(app, region=REGION, queues=QUEUES)
    assert app.conf.worker_prefetch_multiplier == 8
    assert [r.getMessage() for r in caplog.records] == [
        "Keeping worker_prefetch_multiplier=8 set by the application "
        "(celery-cloud recommends 1)"
    ]


def test_configure_warns_when_sigterm_is_not_remapped(monkeypatch, caplog):
    monkeypatch.delenv("REMAP_SIGTERM", raising=False)
    app = Celery("t")
    with caplog.at_level(logging.WARNING, logger="celery_cloud.ecs"):
        configure_sqs_worker(
            app, region=REGION, queues=QUEUES, soft_shutdown_timeout=20
        )
    assert "REMAP_SIGTERM is not 'SIGQUIT'" in caplog.text


def test_configure_refuses_another_broker():
    app = Celery("t", broker="redis://localhost")
    with pytest.raises(ValueError) as exc:
        configure_sqs_worker(app, region=REGION, queues=QUEUES)
    assert str(exc.value) == (
        "The app already has a broker that is not SQS: 'redis://localhost'"
    )


def test_configure_refuses_a_prefetch_below_one():
    with pytest.raises(ValueError) as exc:
        configure_sqs_worker(Celery("t"), region=REGION, queues=QUEUES, prefetch=0)
    assert str(exc.value) == "prefetch must be 1 or more, got 0"


@pytest.mark.parametrize("timeout", [0, 120, 300])
def test_configure_refuses_a_soft_shutdown_out_of_range(timeout):
    with pytest.raises(ValueError) as exc:
        configure_sqs_worker(
            Celery("t"), region=REGION, queues=QUEUES, soft_shutdown_timeout=timeout
        )
    assert str(exc.value) == (
        "soft_shutdown_timeout must be between 0 and the ECS stopTimeout "
        f"(120 s at most), got {timeout}"
    )


# -- check_queue_visibility ----------------------------------------------------


@pytest.fixture
def sqs(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    with mock_aws():
        yield boto3.client("sqs", region_name=REGION)


def test_visibility_shorter_than_the_longest_task_is_reported(sqs, caplog):
    short = sqs.create_queue(QueueName="short", Attributes={"VisibilityTimeout": "600"})
    long = sqs.create_queue(QueueName="long", Attributes={"VisibilityTimeout": "18000"})
    app = Celery("t")
    app.conf.task_time_limit = 900
    queues = {
        "short": QueueSpec(url=short["QueueUrl"]),  # uses task_time_limit
        "long": QueueSpec(url=long["QueueUrl"], max_task_seconds=14400),
    }
    with caplog.at_level(logging.WARNING, logger="celery_cloud.ecs"):
        problems = check_queue_visibility(app, queues, sqs=sqs)
    assert problems == [
        "Queue 'short': VisibilityTimeout 600 s is shorter than its longest task "
        "(900 s); a running task can be delivered again (SQS allows up to 43200 s)"
    ]
    assert problems[0] in caplog.text


def test_visibility_is_not_checked_without_a_known_duration(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("no AWS call expected")

    monkeypatch.setattr(
        boto3, "client", lambda name: type("C", (), {"get_queue_attributes": fail})()
    )
    assert check_queue_visibility(Celery("t"), QUEUES) == []
