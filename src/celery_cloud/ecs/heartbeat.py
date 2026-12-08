"""Health of a worker for the ``healthCheck`` of an ECS container.

``celery inspect ping`` does not work with SQS: the broker has no broadcast, so
there is no remote control to answer it. Instead, a bootstep of the consumer
touches a file every few seconds and the container health check
(``python -m celery_cloud.ecs.healthcheck``) fails when the file is too old.

The file is touched by a timer of the consumer itself, not by a separate thread:
if the consumer loop hangs, the file stops being updated and ECS replaces the
task. It is created when the consumer starts and deleted when it stops, so a
worker that is shutting down is not reported as healthy.

Example::

    from celery_cloud.ecs import install_heartbeat

    install_heartbeat(app)  # /tmp/celery-heartbeat, every 15 s
"""

import logging
import time
from pathlib import Path
from typing import Any

from celery import Celery, bootsteps

logger = logging.getLogger("celery_cloud.ecs")

#: Default heartbeat file
# A liveness flag with no data in it: a world-writable directory is fine
DEFAULT_HEARTBEAT_FILE = "/tmp/celery-heartbeat"  # nosec B108
#: Default seconds between two touches of the file
DEFAULT_HEARTBEAT_INTERVAL = 15.0
#: Key of the app configuration that holds the heartbeat settings
CONFIG_KEY = "celery_cloud_heartbeat"


def touch(path: Path) -> None:
    """Create the file or update its modification time.

    Args:
        path: The heartbeat file.
    """
    path.touch(exist_ok=True)


class HeartbeatStep(bootsteps.StartStopStep):  # type: ignore[misc]
    """Consumer bootstep that touches the heartbeat file from the consumer timer."""

    requires = ("celery.worker.consumer.tasks:Tasks",)

    def __init__(self, parent: Any, **kwargs: Any) -> None:
        super().__init__(parent, **kwargs)
        settings = parent.app.conf.get(CONFIG_KEY) or {}
        self.path = Path(settings.get("path", DEFAULT_HEARTBEAT_FILE))
        self.interval = float(settings.get("interval", DEFAULT_HEARTBEAT_INTERVAL))
        self.tref: Any = None

    def start(self, parent: Any) -> None:
        """Touch the file now and then every ``interval`` seconds."""
        touch(self.path)
        self.tref = parent.timer.call_repeatedly(self.interval, touch, (self.path,))
        logger.info("Heartbeat every %s s in %s", self.interval, self.path)

    def stop(self, parent: Any) -> None:
        """Stop touching the file and delete it."""
        if self.tref is not None:
            self.tref.cancel()
            self.tref = None
        self.path.unlink(missing_ok=True)

    def shutdown(self, parent: Any) -> None:
        """Same as :meth:`stop`."""
        self.stop(parent)


def install_heartbeat(
    app: Celery,
    path: str = DEFAULT_HEARTBEAT_FILE,
    interval: float = DEFAULT_HEARTBEAT_INTERVAL,
) -> None:
    """Add the heartbeat bootstep to the consumer of the app's workers.

    Args:
        app: The Celery application.
        path: The heartbeat file (use the same in the health check).
        interval: Seconds between two touches. The health check's ``--max-age``
            should be at least three times this value.

    Raises:
        ValueError: ``interval`` is not positive.
    """
    if interval <= 0:
        raise ValueError(f"interval must be positive, got {interval}")
    app.conf[CONFIG_KEY] = {"path": path, "interval": interval}
    app.steps["consumer"].add(HeartbeatStep)


def check(path: str | Path, max_age: float, now: float | None = None) -> int:
    """Check that the heartbeat file exists and is recent.

    Args:
        path: The heartbeat file.
        max_age: Maximum age of the file, in seconds.
        now: The current time (``time.time()`` by default; for tests).

    Returns:
        int: ``0`` when healthy, ``1`` otherwise (the exit code of the check).
    """
    try:
        modified = Path(path).stat().st_mtime
    except FileNotFoundError:
        logger.error("Unhealthy: heartbeat file %s does not exist", path)
        return 1
    age = (time.time() if now is None else now) - modified
    if age > max_age:
        logger.error("Unhealthy: heartbeat %.0f s old (max %s s)", age, max_age)
        return 1
    return 0
