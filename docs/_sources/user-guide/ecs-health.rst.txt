ECS workers: health check
=========================

ECS replaces a task whose container health check fails. For a Celery worker the
usual check is ``celery inspect ping``, but it **does not work with SQS**: it is a
broadcast through the broker, and SQS has no broadcast (there is no remote control
at all). A process check is not enough either: the process can be alive with its
consumer loop stuck.

The heartbeat file
------------------

:func:`~celery_cloud.ecs.install_heartbeat` adds a bootstep to the consumer of the
worker. It touches a file when the consumer starts and then every ``interval``
seconds, **from the consumer's own timer**: if the loop that receives messages
hangs, the file stops being touched. It deletes the file when the consumer stops,
so a worker that is shutting down is not reported as healthy.

.. code-block:: python

   from celery_cloud.ecs import install_heartbeat

   install_heartbeat(app)                                       # defaults
   install_heartbeat(app, path="/tmp/heartbeat", interval=10)   # custom

.. mermaid::

   sequenceDiagram
       participant C as Consumer loop
       participant F as /tmp/celery-heartbeat
       participant E as ECS health check
       C->>F: touch (start)
       loop every 15 s
           C->>F: touch
       end
       loop every 30 s
           E->>F: python -m celery_cloud.ecs.healthcheck --max-age 60
           F-->>E: exit 0 (fresh) / 1 (missing or old)
       end
       Note over E: 3 failures in a row: ECS replaces the task

The health check command
------------------------

``python -m celery_cloud.ecs.healthcheck`` exits with 0 when the file exists and is
younger than ``--max-age`` seconds, and with 1 otherwise (the reason goes to
stderr, which ECS keeps in the task's health status):

.. code-block:: json

   "healthCheck": {
     "command": ["CMD", "python", "-m", "celery_cloud.ecs.healthcheck",
                 "--file", "/tmp/celery-heartbeat", "--max-age", "60"],
     "interval": 30,
     "timeout": 10,
     "retries": 3,
     "startPeriod": 60
   }

Choosing the values:

* ``--max-age`` at least **three times** the heartbeat ``interval``, so one late
  tick does not fail the check.
* ``startPeriod`` covers the start of the worker (imports, connection to SQS).
* The check runs every ``interval`` seconds of the health check; with ``retries`` 3
  a hung worker is replaced after about ``max-age + 3 × interval``.

A long task does **not** make the worker unhealthy: with a prefork pool the task
runs in a child process while the consumer loop keeps ticking. With the ``solo``
pool the task runs in the consumer itself and blocks the timer: use prefork (or
threads) for long tasks, or a ``--max-age`` above the longest task.

The complete task definition is in :doc:`../infrastructure/ecs-service`.
