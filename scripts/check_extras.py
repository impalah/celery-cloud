"""Check what each installation of celery-cloud can import (core, lambda, ecs).

Run it with the interpreter of an environment where the wheel was installed with
one variant, and in isolated mode so the source tree is not imported instead::

    python -I scripts/check_extras.py core      # pip install celery-cloud
    python -I scripts/check_extras.py lambda    # pip install "celery-cloud[lambda]"
    python -I scripts/check_extras.py ecs       # pip install "celery-cloud[ecs]"

Exits with 0 when every expected import works and every module of a missing extra
fails with the message that names the extra; prints each failure otherwise.
"""

import importlib
import importlib.util
import sys

CORE = [
    "celery_cloud",
    "celery_cloud.client",
    "celery_cloud.messaging",
    "celery_cloud.serialization",
    "celery_cloud.queues",
    "celery_cloud.signals",
]
EXTRA_MODULES = {
    "lambda": ["celery_cloud.runners.aws_lambda", "celery_cloud.models.task_model"],
    "ecs": ["celery_cloud.ecs", "celery_cloud.ecs.healthcheck"],
}
#: Third-party modules a variant must NOT install
FORBIDDEN = {
    "core": ["pynamodb", "loguru", "celery", "kombu"],
    "lambda": ["celery", "kombu"],
    "ecs": ["pynamodb", "loguru"],
}


def check_core() -> list[str]:
    failures = []
    for module in CORE:
        try:
            importlib.import_module(module)
        except ImportError as exc:
            failures.append(f"{module}: core module does not import ({exc})")
    return failures


def check_extra(extra: str, installed: bool) -> list[str]:
    failures = []
    hint = f"pip install 'celery-cloud[{extra}]'"
    for module in EXTRA_MODULES[extra]:
        try:
            importlib.import_module(module)
        except ImportError as exc:
            if installed:
                failures.append(f"{module}: does not import with [{extra}] ({exc})")
            elif hint not in str(exc):
                failures.append(f"{module}: unhelpful error without [{extra}]: {exc}")
        else:
            if not installed:
                failures.append(f"{module}: imports without the [{extra}] extra")
    return failures


def check_forbidden(variant: str) -> list[str]:
    return [
        f"{module}: installed by the '{variant}' variant"
        for module in FORBIDDEN[variant]
        if importlib.util.find_spec(module) is not None
    ]


def main(variant: str) -> int:
    failures = check_core()
    for extra in EXTRA_MODULES:
        failures += check_extra(extra, installed=extra == variant)
    failures += check_forbidden(variant)
    for failure in failures:
        print(f"FAIL {failure}")
    print(f"{variant}: {'OK' if not failures else f'{len(failures)} failure(s)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in FORBIDDEN:
        sys.exit(f"usage: {sys.argv[0]} core|lambda|ecs")
    sys.exit(main(sys.argv[1]))
