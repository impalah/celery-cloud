# Registro: extras `[lambda]` y `[ecs]` (0.3.0)

Fecha: 2026-12-08 · Commit `332b6f3` (rama `feature/extras-0.3.0`, integrada en `main`), etiqueta `v0.3.0` · Plan: [`09-plan-extras.md`](09-plan-extras.md). **Publicado en PyPI** el 2026-12-08.

## Resultado

| Métrica | 0.2.0 | 0.3.0 |
|---|---|---|
| Tests | 545 | **614** |
| Cobertura | 99 % | **99 %** (`queues.py` y `ecs/` al 100 %) |
| ruff, mypy (strict), bandit | 0 | **0** (ruff con TID251 nueva) |
| Sphinx `-W` | sin avisos | **sin avisos** (con `--all-extras`) |
| `make check-extras` | — | core, lambda y ecs **OK** |

## Qué se hizo, por fase

- **F0:** rama, `make bump-version PART=minor` (0.2.0 → 0.3.0, ya publicada en PyPI), y búsqueda en PyPI (ver `09`).
- **F1:** `pyproject.toml` con el núcleo y los extras. `_extras.require()` en `runners/__init__.py`, `models/__init__.py`, `logging.py` y `ecs/__init__.py`, con mensaje `... needs the '<extra>' extra (missing module '<m>'): pip install 'celery-cloud[<extra>]'`.
- **F2:**
  - Regla ruff TID251 con `per-file-ignores`. Comprobado que un `import pynamodb` en `client.py` la dispara y hace fallar `check_extras.py core`.
  - `scripts/check_extras.py`, job `extras` en `ci.yml`, el mismo paso en `release.yml` y `make check-extras`.
  - `tests/test_extras_boundaries.py`, que comprueba el texto exacto de los mensajes y que el núcleo no carga ningún extra.
- **F3:** `celery_cloud/queues.py`: `queue_depth`, `oldest_message_age`, `running_tasks`, `backlog_per_task`, `publish_backlog` y `publish_backlog_handler`. Tests en `tests/test_queues.py`, con moto y `Stubber` para ECS.
- **F4:**
  - `celery_cloud/ecs/`: `config`, `heartbeat`, `healthcheck` y `shutdown`. Tests en `tests/ecs/`, que incluyen un worker real en proceso que toca el fichero de latido.
  - Prueba e2e `documentation/evidence/e2e/ecs/ecs_worker_check.py` (ver abajo).
- **F5:** Sphinx:
  - `index`, `installation`, `concepts`, `infrastructure`, `api`, `api/logging`, `user-guide` y `infrastructure/runner-image` actualizadas;
  - páginas nuevas `upgrading`, `ecs-workers`, `user-guide/ecs-{configuration,health,autoscaling,shutdown}`, `infrastructure/ecs-{service,autoscaling}`, `api/ecs` y `api/queues`;
  - `docs.yml`, `ci.yml` y `make docs` compilan con `--all-extras`.
- **F6:**
  - Siete ejemplos en `pages_source/examples/ecs/`: `celery_app.py`, `tasks.py`, `merge_existing_options.py`, `backlog_publisher.py`, `Dockerfile`, `task-definition.json` y `scaling-policy.json`;
  - `examples/client/ecs_client.py`;
  - `tests/integration/test_docs_examples_ecs.py` valida los JSON contra el modelo de la API de AWS con `Stubber`.
- **F7:**
  - `README.md`, `CHANGELOG.md` (nuevo) y `CLAUDE.md`;
  - `Dockerfile` del runner con `--extra lambda --extra msgpack --extra yaml`;
  - `[tool.mutmut]` con los módulos nuevos.

## Imagen del runner

Construida en local (`docker build --platform linux/amd64`):
- `import celery_cloud.runners.aws_lambda`, msgpack y yaml presentes y **Celery ausente**;
- con el RIE (`docker run -p 9123:8080`), una invocación con `{"Records": []}` devuelve `status: completed`.

No se procesó un evento real: necesitaría DynamoDB.

## Prueba e2e del worker en ECS (2026-12-08)

Worker Celery 5.7 real (prefork, concurrencia 1) y SQS simulado con `moto_server` 5.2.5, `REMAP_SIGTERM=SIGQUIT` y apagado suave de 2 s. **15/15:**

```
PASS heartbeat file created
PASS healthcheck passes while running
PASS 3 quick tasks run
PASS queue empty afterwards: QueueDepth(visible=0, in_flight=0, delayed=0)
PASS slow task started
PASS depth sees the running task in flight: QueueDepth(visible=1, in_flight=1, delayed=0)
PASS backlog per task counts it: 2.0
PASS worker exits within the budget (2 s + cold shutdown): 3.1 s, exit code 0
PASS slow task did not finish in the first worker
PASS heartbeat file deleted on stop
PASS unfinished message back in the queue (before the 600 s visibility): QueueDepth(visible=2, in_flight=0, delayed=0) after 1.0 s
PASS second worker runs the slow task to the end
PASS slow task started twice (re-run, not lost): [...]
PASS no duplicate copy of the message
PASS quick task queued behind it also ran
```

Para repetirla:

```bash
uvx --from "moto[server]" moto_server -p 5556 &
uv run python documentation/evidence/e2e/ecs/ecs_worker_check.py
```

## Pendiente

- **Publicación (F8), hecha el 2026-12-08:**
  - a petición del propietario, directa a PyPI sin TestPyPI ni fase de dependencia git: push de `main` con el commit `332b6f3` y la etiqueta `v0.3.0`;
  - `release.yml` pasó la calidad y la comprobación de extras y publicó; comprobado instalando `celery-cloud[ecs]==0.3.0` desde PyPI (`check_extras.py ecs` OK).
- **Imagen del runner 0.3.0 en ECR: no publicada**, por decisión del propietario, hasta que alguien la necesite. La documentación (`upgrading`, `infrastructure/runner-image`) dice que se construya desde el `Dockerfile`.
- **Verificación en AWS real:**
  - la tarea ECS con `healthCheck` y `stopTimeout`;
  - el reencolado con SQS real;
  - el publicador con EventBridge Scheduler;
  - la política de escalado;
  - los comandos de `infrastructure/ecs-*.rst`.
- **Control sin `REMAP_SIGTERM`:** la e2e no ejecuta el caso contrario (apagado *warm* que espera a la tarea larga). Lo documenta el código de Celery, no una prueba propia.
- **Mutación:** `make mutation` sobre los módulos nuevos (añadidos a `only_mutate`), sin ejecutar: es manual y lenta.
- **Formato:** `ruff format --check src` señala 7 ficheros anteriores a este trabajo; no se han tocado.
