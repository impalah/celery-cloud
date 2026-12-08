.. _ecs-workers:

Celery workers on ECS
=====================

Some work does not fit a Lambda function: tasks that run for hours, prefork pools,
persistent connections to a database in a VPC, SMTP. For that work keep ordinary
Celery workers and run them as an ECS service. The ``ecs`` extra adds what a plain
Celery worker lacks there:

.. list-table::
   :header-rows: 1
   :widths: 30 35 35

   * - Problem on ECS + SQS
     - What celery-cloud[ecs] gives
     - Guide
   * - SQS options scattered in every project, easy to overwrite
     - :func:`~celery_cloud.ecs.configure_sqs_worker` merges them and sets safe defaults
     - :doc:`user-guide/ecs-configuration`
   * - ``celery inspect ping`` does not work on SQS (no broadcast)
     - A heartbeat file and ``python -m celery_cloud.ecs.healthcheck``
     - :doc:`user-guide/ecs-health`
   * - ECS scales on CPU, not on pending work
     - The *backlog per task* metric and a publisher for it
     - :doc:`user-guide/ecs-autoscaling`
   * - ECS kills the container 120 s at most after ``SIGTERM``
     - A soft shutdown that fits, and messages given back to the queue
     - :doc:`user-guide/ecs-shutdown`

Everything else is plain Celery: your app, your queues, your tasks and your result
backend. The toolkit knows nothing about accounts or naming conventions; it only
receives queue URLs and names.

.. mermaid::

   graph TB
       subgraph Image["Worker image: celery-cloud[ecs]"]
           App["celery_app.py<br/>configure_sqs_worker · install_heartbeat"]
           Tasks["tasks.py<br/>(your tasks, idempotent)"]
       end
       SQS["SQS queues<br/>(VisibilityTimeout >= longest task)"]
       ECS["ECS service<br/>healthCheck · stopTimeout"]
       Pub["Backlog publisher<br/>celery_cloud.queues (core)"]
       CW["CloudWatch metric<br/>BacklogPerTask"]

       SQS -- "receive (long polling)" --> App
       App --> Tasks
       ECS -- "runs / stops" --> Image
       Pub -- "GetQueueAttributes + DescribeServices" --> SQS
       Pub -- "PutMetricData" --> CW
       CW -- "target tracking" --> ECS

Install
-------

.. code-block:: bash

   pip install "celery-cloud[ecs]"

It brings ``celery[sqs]`` 5.5 or newer (the soft shutdown appeared in 5.5). Pin the
exact Celery version in your project.

The client does not change
--------------------------

Applications send tasks with a plain Celery client, exactly as for the Lambda
runner; they do not need ``celery-cloud``:

.. literalinclude:: examples/client/ecs_client.py
   :language: python
   :caption: ecs_client.py

Guides
------

.. toctree::
   :maxdepth: 1

   user-guide/ecs-configuration
   user-guide/ecs-health
   user-guide/ecs-autoscaling
   user-guide/ecs-shutdown

The AWS side (task definition, task role, scaling policy) is described in
:doc:`infrastructure/ecs-service` and :doc:`infrastructure/ecs-autoscaling`; the
code of every example is in ``pages_source/examples/ecs/`` and is exercised by the
test suite.
