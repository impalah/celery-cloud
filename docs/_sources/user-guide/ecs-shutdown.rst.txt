ECS workers: shutdown
=====================

ECS stops tasks all the time: deployments, scale in, Fargate Spot interruptions,
replacements after a failed health check. It sends ``SIGTERM`` to the container and
``SIGKILL`` when the ``stopTimeout`` of the container definition expires (30 s by
default, **120 s at most**).

What Celery does with SIGTERM
-----------------------------

By default ``SIGTERM`` starts Celery's *warm* shutdown: stop receiving and wait for
the running tasks **with no time limit**. A long task is then killed by ``SIGKILL``
halfway, and its message only comes back when the visibility timeout of the queue
expires (hours, for a queue of long tasks).

Celery 5.5 added the *soft* shutdown. With ``REMAP_SIGTERM=SIGQUIT`` in the
environment, ``SIGTERM`` starts a cold shutdown that first waits up to
``worker_soft_shutdown_timeout`` seconds for the running tasks, then gives the
unfinished messages back to the queue and exits before ``SIGKILL``. With the SQS
transport, giving a message back changes its visibility so it reappears after
``wait_time_seconds``: the same message, not a copy.

.. mermaid::

   sequenceDiagram
       participant E as ECS
       participant W as Worker (REMAP_SIGTERM=SIGQUIT)
       participant Q as SQS
       E->>W: SIGTERM
       W->>W: stop receiving
       W->>W: wait for running tasks (≤ soft shutdown timeout)
       W->>Q: delete finished messages (acks_late)
       W->>Q: unfinished: visible again
       W-->>E: exit
       Note over E,W: stopTimeout (≤ 120 s): SIGKILL if still running
       Q->>Q: another worker receives the unfinished tasks

Configuring it
--------------

:func:`~celery_cloud.ecs.shutdown_budget` gives the soft shutdown time that fits in
the ``stopTimeout``, keeping a margin for the cold shutdown itself:

.. code-block:: python

   from celery_cloud.ecs import configure_sqs_worker, shutdown_budget

   configure_sqs_worker(
       app,
       region="eu-west-1",
       queues=QUEUES,
       soft_shutdown_timeout=shutdown_budget(stop_timeout=120),  # 110 s
   )

Three pieces must agree:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Where
     - Value
   * - Container definition
     - ``"stopTimeout": 120``
   * - Container environment (image or task definition)
     - ``REMAP_SIGTERM=SIGQUIT``
   * - App
     - ``soft_shutdown_timeout=shutdown_budget(stop_timeout=120)``

:func:`~celery_cloud.ecs.configure_sqs_worker` logs a warning when a soft shutdown
timeout is set but ``REMAP_SIGTERM`` is not ``SIGQUIT``, because then ``SIGTERM``
still means the warm shutdown. It also sets ``worker_enable_soft_shutdown_on_idle``,
so an idle worker gives back the messages it had reserved.

Tasks must survive a stop
-------------------------

A task longer than the budget **is interrupted and runs again from the start** in
another worker. No setting avoids it: 120 s is the ECS maximum, and a task of four
hours will meet deployments. Write tasks so that running them twice is harmless:

* **Idempotent:** check a key before doing the work (the invoice already sent).
* **Resumable:** record the progress with each chunk of work and continue from it.

.. literalinclude:: ../examples/ecs/tasks.py
   :language: python
   :caption: tasks.py
   :pyobject: rebuild_report

For work that must not be interrupted at all, protect the task while it runs (ECS
*task scale-in protection*) and keep deployments for quiet hours; it still does not
cover Spot interruptions or failures.
