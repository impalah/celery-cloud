# Plan de los extras `[lambda]` y `[ecs]` (0.3.0)

Fecha: 2026-12-08. El plan completo, con fases F0-F8, tareas y criterios de aceptación, está fuera de este repositorio: `/home/linus/projects/cloud-migration/plan-celery-cloud-0.3.0.md` (estudio de migración de Cadentzia y Coloqvio a AWS, §8.3). Aquí quedan la nota de F0 y lo que cambió respecto al plan; el resultado está en [`10-registro-extras.md`](10-registro-extras.md).

## F0.4: ¿existe ya algo en PyPI?

Búsqueda del 2026-12-08:
- **Salud por fichero de latido de workers Celery.** Hay paquetes pequeños, como `celery-pulse` y `celery-live`, y el patrón está muy documentado (Kubernetes, Maykin, Open Forms): un *bootstep* que toca un fichero y una sonda que comprueba su edad.
- **Autoescalado de ECS por *backlog per task*.** Lo recomienda la documentación de AWS, pero no he encontrado ninguna biblioteca que lo calcule y publique.
- **Configuración SQS segura y apagado dentro del `stopTimeout`.** Nada empaquetado: solo discusiones, como celery/celery#7283.

Decisión: escribir el extra. La parte de salud ocupa unas 100 líneas; no compensa una dependencia externa, y así sigue el mismo estilo que el resto (logging estándar, sin estado global).

## Cambios respecto al plan

| Plan | Hecho | Motivo |
|---|---|---|
| `QueueSpec.visibility_timeout` como configuración de cada cola | `QueueSpec.max_task_seconds` y `check_queue_visibility()`, que lee el atributo real de la cola | Con `predefined_queues`, kombu no crea las colas ni envía `VisibilityTimeout` al recibir (`kombu/transport/SQS/__init__.py`): solo cuenta el atributo de la propia cola. Configurarlo en el worker no tendría efecto. |
| `sqs_transport_options(..., default_visibility_timeout=3600)` | Sin ese parámetro | La opción `visibility_timeout` del transporte solo se aplica a las colas que crea kombu. |
| Apagado: "verificar si kombu devuelve el mensaje antes de que venza la visibilidad" | Verificado | En el apagado en frío, kombu llama a `ChangeMessageVisibility` con `wait_time_seconds` sobre el mensaje marcado `redelivered`: es el mismo mensaje, no una copia. La e2e lo confirma: vuelve en 1 s, frente a los 600 s de la cola. |
| El apagado suave basta con `worker_soft_shutdown_timeout` | Necesita además `REMAP_SIGTERM=SIGQUIT` en el entorno | SIGTERM inicia el apagado *warm* de Celery, sin límite de tiempo. Solo SIGQUIT (o SIGTERM remapeado) pasa por el apagado suave (`celery/apps/worker.py`). `configure_sqs_worker` avisa si falta la variable. |
| 7.4: `PLATFORM` del `makefile` a `linux/amd64,linux/arm64` | Se queda en `linux/amd64` | La imagen del runner es de **Lambda**, que no admite índices multiarquitectura: cada función tiene una sola arquitectura. La imagen multiarquitectura es la del **worker de ECS** (ejemplo `pages_source/examples/ecs/Dockerfile`). |
| 6.4: el `Dockerfile` de `pages_source/examples/server` debe instalar `[lambda]` | Sin cambios | Parte de la imagen publicada del runner (`FROM .../lambda-runner`), que ya incluye el extra. |
| 7.6: Terraform `lambda-runner` | Sin cambios | No instala dependencias, solo apunta a la imagen. |
| `metrics.py` en `[lambda]` | En el núcleo, como módulo | Solo importa `settings`. Lo usa únicamente el runner, pero importarlo sin extras no falla. |
| `ecs-workers.rst` y `toctree` en `user-guide.rst` | `ecs-workers.rst` como sección propia del índice, con el `toctree` de las cuatro guías `user-guide/ecs-*.rst` | Una página en dos `toctree` duplica la navegación. `user-guide.rst` enlaza a la sección. |
| F8 (TestPyPI, git tag, PyPI) | No ejecutado | Publicar es una acción externa que decide el propietario. |
