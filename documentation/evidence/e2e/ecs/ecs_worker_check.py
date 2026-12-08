"""End-to-end check of celery-cloud[ecs] with a REAL Celery worker (no AWS).

Needs a moto server (simulated SQS) and the project environment with both extras:

    uvx --from "moto[server]" moto_server -p 5556 &
    uv run python documentation/evidence/e2e/ecs/ecs_worker_check.py

Checks, in order:
1. configure_sqs_worker produces a worker that consumes the predefined queue
   (3 quick tasks are run, the queue ends empty);
2. queue_depth / backlog_per_task see visible and in-flight messages;
3. the heartbeat file exists while the worker runs, the healthcheck command
   passes, and the file is deleted when it stops;
4. SIGTERM with REMAP_SIGTERM=SIGQUIT during a long task: the worker exits within
   the soft shutdown budget, the message comes back to the queue (not a copy),
   and a second worker runs the task to the end.
"""

import os
import signal
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path

import boto3

from celery_cloud import queues as q

HERE = Path(__file__).resolve().parent
HOSTPORT = os.environ.get("E2E_SQS_HOSTPORT", "127.0.0.1:5556")
os.environ.update(
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    AWS_DEFAULT_REGION="eu-west-1",
    AWS_ENDPOINT_URL=f"http://{HOSTPORT}",
)
sqs = boto3.client("sqs")
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f": {detail}" if detail else ""), flush=True)


def wait_for(condition, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.2)
    return False


def start_worker(env: dict[str, str], log: Path) -> subprocess.Popen:
    command = [sys.executable, "-m", "celery", "--app", "e2e_ecs_app", "worker",
               "--queues", "default", "--pool", "prefork", "--concurrency", "1",
               "--loglevel", "INFO", "--without-gossip", "--without-mingle"]
    return subprocess.Popen(  # nosec B603
        command, cwd=HERE, env=env, stdout=log.open("w"), stderr=subprocess.STDOUT
    )


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="ecs-e2e-"))
    marks = work / "marks"
    marks.mkdir()
    url = sqs.create_queue(
        QueueName=f"e2e-default-{int(time.time())}",
        Attributes={"VisibilityTimeout": "600"},
    )["QueueUrl"]
    heartbeat = work / "heartbeat"
    env = {
        **os.environ,
        "E2E_SQS_HOSTPORT": HOSTPORT,
        "E2E_QUEUE_URL": url,
        "E2E_MARKS": str(marks),
        "E2E_HEARTBEAT": str(heartbeat),
        "E2E_SOFT_SHUTDOWN": "2",
        "REMAP_SIGTERM": "SIGQUIT",
        "PYTHONPATH": str(HERE),
    }
    sys.path.insert(0, str(HERE))
    os.environ.update({k: env[k] for k in ("E2E_SQS_HOSTPORT", "E2E_QUEUE_URL",
                                            "E2E_MARKS", "E2E_HEARTBEAT",
                                            "REMAP_SIGTERM")})
    import e2e_ecs_app as app_module  # the client side: same app, only sends

    # 1. quick tasks
    worker = start_worker(env, work / "worker1.log")
    check("heartbeat file created", wait_for(heartbeat.exists, 30))
    hc = [sys.executable, "-m", "celery_cloud.ecs.healthcheck", "--file", str(heartbeat),
          "--max-age", "5"]
    check("healthcheck passes while running",
          subprocess.run(hc, check=False).returncode == 0)  # nosec B603
    for n in range(3):
        app_module.quick.delay(n)
    check("3 quick tasks run",
          wait_for(lambda: all((marks / f"quick-{n}").exists() for n in range(3)), 30))
    check("queue empty afterwards",
          wait_for(lambda: q.queue_depth(url, sqs=sqs).pending == 0, 30),
          str(q.queue_depth(url, sqs=sqs)))

    # 2. depth while a slow task is in flight
    app_module.slow.delay("a", 20)
    check("slow task started", wait_for((marks / "slow-a-start").exists, 30))
    app_module.quick.delay(99)  # waits behind the slow one (concurrency 1, prefetch 1)
    time.sleep(2)
    depth = q.queue_depth(url, sqs=sqs)
    check("depth sees the running task in flight", depth.in_flight >= 1, str(depth))
    q.running_tasks = lambda cluster, service, ecs=None: 1  # no ECS here
    backlog = q.backlog_per_task([url], cluster="c", service="s", sqs=sqs)
    check("backlog per task counts it", backlog >= 1, str(backlog))

    # 3./4. SIGTERM in the middle of the slow task
    stopped_at = time.monotonic()
    worker.send_signal(signal.SIGTERM)
    try:
        worker.wait(timeout=30)
        took = time.monotonic() - stopped_at
        check("worker exits within the budget (2 s + cold shutdown)", took < 15,
              f"{took:.1f} s, exit code {worker.returncode}")
    except subprocess.TimeoutExpired:
        worker.kill()
        check("worker exits within the budget (2 s + cold shutdown)", False, "timeout")
    check("slow task did not finish in the first worker",
          not (marks / "slow-a-end").exists())
    check("heartbeat file deleted on stop", not heartbeat.exists())
    # quick-99 was waiting (visible); the slow message must join it, long before
    # the 600 s visibility timeout of the queue would have released it
    released_at = time.monotonic()
    released = wait_for(
        lambda: q.queue_depth(url, sqs=sqs)
        == q.QueueDepth(visible=2, in_flight=0, delayed=0),
        60,
    )
    check("unfinished message back in the queue (before the 600 s visibility)",
          released,
          f"{q.queue_depth(url, sqs=sqs)} after {time.monotonic() - released_at:.1f} s")

    worker2 = start_worker(env, work / "worker2.log")
    check("second worker runs the slow task to the end",
          wait_for((marks / "slow-a-end").exists, 60))
    starts = (marks / "slow-a-start").read_text().split()
    check("slow task started twice (re-run, not lost)", len(starts) == 2, str(starts))
    check("no duplicate copy of the message",
          wait_for(lambda: q.queue_depth(url, sqs=sqs).pending == 0, 30)
          and len((marks / "slow-a-start").read_text().split()) == 2)
    check("quick task queued behind it also ran",
          wait_for((marks / "quick-99").exists, 30))
    worker2.send_signal(signal.SIGTERM)
    worker2.wait(timeout=30)

    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed; logs in {work}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
