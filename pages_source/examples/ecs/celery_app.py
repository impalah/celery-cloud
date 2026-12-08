"""Celery application of a worker that runs on ECS and consumes SQS queues.

An ordinary Celery app: celery-cloud[ecs] only adds the SQS settings, the
heartbeat for the container health check and the soft shutdown. The queues
already exist (created by the infrastructure); their URLs come from the
environment of the ECS task.
"""

import os

from celery import Celery
from celery.signals import worker_ready

from celery_cloud.ecs import (
    QueueSpec,
    check_queue_visibility,
    configure_sqs_worker,
    install_heartbeat,
    shutdown_budget,
)

REGION = os.environ.get("AWS_REGION", "eu-west-1")

QUEUES = {
    # short tasks: invoices, e-mails...
    "default": QueueSpec(url=os.environ["DEFAULT_QUEUE_URL"], max_task_seconds=300),
    # reports that can take hours: the queue needs a VisibilityTimeout above 4 h
    "long": QueueSpec(url=os.environ["LONG_QUEUE_URL"], max_task_seconds=4 * 3600),
}

app = Celery("billing", include=["tasks"])
app.conf.update(
    task_default_queue="default",
    task_routes={"tasks.rebuild_report": {"queue": "long"}},
    # the result backend is your choice (Redis, a database...); None to ignore results
    result_backend=os.environ.get("RESULT_BACKEND"),
)

configure_sqs_worker(
    app,
    region=REGION,
    queues=QUEUES,
    # stopTimeout of the container definition is 120 s: 110 s for running tasks
    soft_shutdown_timeout=shutdown_budget(stop_timeout=120),
)
install_heartbeat(app)  # /tmp/celery-heartbeat, read by the container health check


@worker_ready.connect
def warn_about_short_visibility(sender, **kwargs):
    """Log a warning if a queue would deliver a running task again."""
    check_queue_visibility(app, QUEUES)
