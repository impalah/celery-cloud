"""Worker app of the ECS end-to-end check (SQS simulated by a moto server)."""

import os
import time
from pathlib import Path

from celery import Celery

from celery_cloud.ecs import QueueSpec, configure_sqs_worker, install_heartbeat

ENDPOINT = os.environ["E2E_SQS_HOSTPORT"]  # 127.0.0.1:5556
MARKS = Path(os.environ["E2E_MARKS"])
QUEUES = {"default": QueueSpec(url=os.environ["E2E_QUEUE_URL"])}

app = Celery("e2e_ecs", broker=f"sqs://testing:testing@{ENDPOINT}")
app.conf.broker_transport_options = {"is_secure": False, "wait_time_seconds": 1}
app.conf.task_default_queue = "default"
configure_sqs_worker(
    app,
    region="eu-west-1",
    queues=QUEUES,
    soft_shutdown_timeout=float(os.environ.get("E2E_SOFT_SHUTDOWN", "2")),
    wait_time_seconds=1,
)
install_heartbeat(app, path=os.environ["E2E_HEARTBEAT"], interval=0.5)


def mark(name: str) -> None:
    with (MARKS / name).open("a") as f:
        f.write(f"{os.getpid()}\n")


@app.task(name="e2e.quick")
def quick(n: int) -> int:
    mark(f"quick-{n}")
    return n


@app.task(name="e2e.slow")
def slow(key: str, seconds: float) -> str:
    mark(f"slow-{key}-start")
    time.sleep(seconds)
    mark(f"slow-{key}-end")
    return key
