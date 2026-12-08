"""Container health check of a worker: ``python -m celery_cloud.ecs.healthcheck``.

Exits with 0 when the heartbeat file (see :mod:`celery_cloud.ecs.heartbeat`) was
touched less than ``--max-age`` seconds ago, and with 1 otherwise. Use it as the
``healthCheck`` command of the ECS container definition::

    "healthCheck": {
      "command": ["CMD", "python", "-m", "celery_cloud.ecs.healthcheck",
                  "--file", "/tmp/celery-heartbeat", "--max-age", "60"],
      "interval": 30, "timeout": 10, "retries": 3, "startPeriod": 60
    }
"""

import argparse
import logging
import sys
from collections.abc import Sequence

from celery_cloud.ecs.heartbeat import DEFAULT_HEARTBEAT_FILE, check


def main(argv: Sequence[str] | None = None) -> int:
    """Run the health check.

    Args:
        argv: Command line arguments (``sys.argv[1:]`` by default).

    Returns:
        int: The exit code: 0 healthy, 1 unhealthy.
    """
    parser = argparse.ArgumentParser(
        prog="python -m celery_cloud.ecs.healthcheck",
        description="Health check of a Celery worker based on its heartbeat file.",
    )
    parser.add_argument("--file", default=DEFAULT_HEARTBEAT_FILE)
    parser.add_argument("--max-age", type=float, default=60.0)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(message)s")
    return check(args.file, args.max_age)


if __name__ == "__main__":  # pragma: no cover - exercised as a subprocess in tests
    sys.exit(main())
