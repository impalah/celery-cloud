# Changelog

## 0.3.0 (2026-12-08)

### Breaking

- **The Lambda runner dependencies moved to the `lambda` extra.** `pip install celery-cloud` now installs only the core (`boto3`, `pydantic`, `python-dotenv`). Install the runner with `pip install "celery-cloud[lambda]"`. Importing the runner, its models or `celery_cloud.logging` without the extra raises an `ImportError` that names the extra. The repository `Dockerfile` installs it; no 0.3.0 runner image has been published yet (build it from the `Dockerfile`). See [Upgrading to 0.3](https://impalah.github.io/celery-cloud/upgrading.html).

### Added

- `ecs` extra (`celery[sqs]>=5.5,<6`) with `celery_cloud.ecs`, a toolkit for Celery workers on ECS with an SQS broker:
  - `configure_sqs_worker` / `sqs_transport_options`: SQS transport options merged with the existing ones, late acknowledgement, prefetch 1, soft shutdown;
  - `check_queue_visibility`: each queue's `VisibilityTimeout` against its longest task;
  - `install_heartbeat` and `python -m celery_cloud.ecs.healthcheck`: container health check (replaces `celery inspect ping`, which does not work on SQS);
  - `shutdown_budget`: soft shutdown that fits the ECS `stopTimeout`.
- `celery_cloud.queues` (core): queue depth, age of the oldest message, backlog per task of an ECS service and a Lambda handler that publishes it to CloudWatch.
- Documentation: ECS workers guides, ECS infrastructure pages, "Upgrading to 0.3", API reference of the new modules, tested examples in `pages_source/examples/ecs/`.
- CI: `extras` job that installs the wheel as core, core + lambda and core + ecs and checks what each one imports (`scripts/check_extras.py`, `make check-extras`); ruff rule TID251 keeps the dependencies of each extra inside its modules.

### Changed

- The runner image (`Dockerfile`) installs the `lambda`, `msgpack` and `yaml` extras.
- The documentation is built with every extra installed (`uv sync --group docs --all-extras`).

## 0.2.0

Celery parity (retries, eta, time limits, canvas, signals, revoke, serializers), Sphinx documentation, Terraform modules and the MPL-2.0 license.
