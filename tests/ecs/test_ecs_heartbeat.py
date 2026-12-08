"""celery_cloud.ecs.heartbeat and the healthcheck command, with a real worker."""

import os
import subprocess
import sys
import time

import pytest
from celery import Celery
from celery.contrib.testing.worker import start_worker

from celery_cloud.ecs import HeartbeatStep, install_heartbeat
from celery_cloud.ecs.healthcheck import main
from celery_cloud.ecs.heartbeat import check


def wait_for(condition, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_install_refuses_a_non_positive_interval():
    with pytest.raises(ValueError) as exc:
        install_heartbeat(Celery("t"), interval=0)
    assert str(exc.value) == "interval must be positive, got 0"


def test_install_registers_the_consumer_step(tmp_path):
    app = Celery("t")
    install_heartbeat(app, path=str(tmp_path / "hb"), interval=2)
    assert HeartbeatStep in app.steps["consumer"]
    assert app.conf.celery_cloud_heartbeat == {
        "path": str(tmp_path / "hb"),
        "interval": 2,
    }


def test_a_running_worker_keeps_the_file_fresh_and_deletes_it_on_stop(tmp_path):
    path = tmp_path / "heartbeat"
    app = Celery("t", broker="memory://", backend="cache+memory://")
    install_heartbeat(app, path=str(path), interval=0.2)

    @app.task
    def ping():
        return "pong"

    with start_worker(app, pool="solo", perform_ping_check=False, shutdown_timeout=10):
        assert wait_for(path.exists)
        first = path.stat().st_mtime_ns
        assert wait_for(lambda: path.stat().st_mtime_ns > first)
        assert check(path, max_age=5) == 0
        assert ping.delay().get(timeout=10) == "pong"
    assert not path.exists()


def test_the_file_goes_stale_when_the_timer_stops(tmp_path):
    path = tmp_path / "heartbeat"
    app = Celery("t", broker="memory://")
    install_heartbeat(app, path=str(path), interval=0.1)
    with start_worker(
        app, pool="solo", perform_ping_check=False, shutdown_timeout=10
    ) as worker:
        assert wait_for(path.exists)
        step = next(s for s in worker.consumer.steps if isinstance(s, HeartbeatStep))
        step.tref.cancel()  # what a hung consumer loop looks like from outside
        mtime = path.stat().st_mtime
        time.sleep(0.5)
        assert path.stat().st_mtime == mtime
        assert check(path, max_age=60, now=mtime + 61) == 1


def test_check_without_a_file(tmp_path):
    assert check(tmp_path / "missing", max_age=60) == 1


def test_check_fresh_and_old(tmp_path):
    path = tmp_path / "hb"
    path.touch()
    mtime = path.stat().st_mtime
    assert check(path, max_age=60, now=mtime + 30) == 0
    assert check(path, max_age=60, now=mtime + 90) == 1


def test_main_uses_the_arguments(tmp_path):
    path = tmp_path / "hb"
    assert main(["--file", str(path)]) == 1
    path.touch()
    assert main(["--file", str(path), "--max-age", "60"]) == 0


def test_the_module_runs_as_a_command(tmp_path):
    path = tmp_path / "hb"
    path.touch()
    old = time.time() - 120
    os.utime(path, (old, old))
    command = [
        sys.executable,
        "-m",
        "celery_cloud.ecs.healthcheck",
        "--file",
        str(path),
    ]
    assert subprocess.run(command, check=False).returncode == 1  # nosec B603
    assert subprocess.run([*command, "--max-age", "300"], check=False).returncode == 0
