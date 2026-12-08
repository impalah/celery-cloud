ECS workers: configuration
==========================

A worker is an ordinary Celery app. :func:`~celery_cloud.ecs.configure_sqs_worker`
adds the SQS broker settings and the defaults that make a worker safe on SQS.

The example app
---------------

.. literalinclude:: ../examples/ecs/celery_app.py
   :language: python
   :caption: celery_app.py

.. literalinclude:: ../examples/ecs/tasks.py
   :language: python
   :caption: tasks.py

Start it as any Celery worker, one ECS service per group of queues:

.. code-block:: bash

   celery --app celery_app worker --queues default --concurrency 2
   celery --app celery_app worker --queues long --concurrency 1

What configure_sqs_worker sets
------------------------------

.. list-table::
   :header-rows: 1
   :widths: 35 20 45

   * - Setting
     - Value
     - Why
   * - ``broker_url``
     - ``sqs://``
     - Credentials come from the task role, never from the URL. Another broker
       already set raises ``ValueError``.
   * - ``broker_transport_options``
     - merged
     - See `Merging the transport options`_.
   * - ``task_acks_late``
     - ``True``
     - The message is deleted when the task **finishes**, not when it starts: a
       worker that dies leaves it in the queue.
   * - ``task_reject_on_worker_lost``
     - ``True``
     - If a pool process is killed (OOM...), the message goes back to the queue
       instead of being acknowledged.
   * - ``worker_prefetch_multiplier``
     - ``prefetch`` (1)
     - Each process reserves one message at a time; reserved messages are invisible
       to other workers and long tasks would block them.
   * - ``broker_connection_retry_on_startup``
     - ``True``
     - Keep retrying if SQS is not reachable when the container starts.
   * - ``worker_soft_shutdown_timeout`` and ``worker_enable_soft_shutdown_on_idle``
     - the budget, ``True``
     - Only with ``soft_shutdown_timeout``; see :doc:`ecs-shutdown`.

A setting your app already changed from Celery's default is **kept**, with a
warning in the ``celery_cloud.ecs`` logger: the project has the last word.

Merging the transport options
-----------------------------

Projects often have their own ``broker_transport_options`` (an STS role, a backoff
policy per queue...). Assigning a new dict would lose them silently. The options
are merged instead:

* keys the project set are kept; ``region`` must match, ``wait_time_seconds`` (long
  polling, 20 s by default) is only set when absent;
* ``predefined_queues`` is merged queue by queue: a queue keeps its other keys,
  new queues are added, and a queue defined with a **different URL** raises
  ``ValueError`` instead of one of them winning.

.. literalinclude:: ../examples/ecs/merge_existing_options.py
   :language: python
   :caption: merge_existing_options.py

:func:`~celery_cloud.ecs.sqs_transport_options` does the merge alone, without
touching the app.

The visibility timeout belongs to the queue
-------------------------------------------

With ``predefined_queues`` kombu neither creates the queues nor sends a visibility
timeout when it receives: the ``VisibilityTimeout`` **attribute of each queue** is
the one that counts (the ``visibility_timeout`` transport option only applies to
queues kombu creates).

If a task runs longer than that, its message becomes visible again while it is
still running and another worker runs it a second time. Give each queue a
``VisibilityTimeout`` above its longest task (up to 12 hours), which usually means
one queue for short tasks and one for long ones.

:func:`~celery_cloud.ecs.check_queue_visibility` reads the real attribute of every
queue and compares it with :attr:`~celery_cloud.ecs.QueueSpec.max_task_seconds` (or
the app's ``task_time_limit``); the example calls it on ``worker_ready`` and logs a
warning such as::

   Queue 'long': VisibilityTimeout 3600 s is shorter than its longest task (14400 s);
   a running task can be delivered again (SQS allows up to 43200 s)

The task role needs ``sqs:GetQueueAttributes`` for it (it already does to consume).

Logging
-------

The toolkit logs with the standard :mod:`logging` module, logger
``celery_cloud.ecs``, so it goes wherever the worker's logging goes. It does not use
the loguru logger of the Lambda runner.
