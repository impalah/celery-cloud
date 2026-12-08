ECS workers: autoscaling
========================

The ECS default metrics are CPU and memory, which say little about a worker: a
worker waiting on a database is idle in CPU and still saturated. Scale on the
**pending work** instead, divided by the tasks that share it: the *backlog per task*,
the metric AWS recommends for workers that consume SQS.

The metric
----------

.. math::

   \text{backlog per task} = \frac{\sum_{\text{queues}} (\text{visible} + \text{in flight})}{\max(1,\ \text{running tasks})}

* **visible** (``ApproximateNumberOfMessages``): waiting messages.
* **in flight** (``ApproximateNumberOfMessagesNotVisible``): messages being
  processed. They count by default: leaving them out would make a service full of
  long tasks look idle and scale it in, stopping workers in the middle of their
  tasks. Pass ``include_in_flight=False`` to follow AWS's definition strictly.
* **running tasks**: ``runningCount`` of the ECS service. With no task running the
  metric is the whole backlog, so the policy sees work waiting.

:func:`celery_cloud.queues.backlog_per_task` computes it with ``GetQueueAttributes``
(immediate) and ``DescribeServices``; :func:`~celery_cloud.queues.publish_backlog`
sends it to CloudWatch with the dimensions ``ClusterName`` and ``ServiceName``.

.. note::

   ``GetQueueAttributes`` does not return the age of the oldest message. For alarms
   on it use :func:`~celery_cloud.queues.oldest_message_age`, which reads
   ``ApproximateAgeOfOldestMessage`` from CloudWatch (it lags a few minutes, and
   returns ``None``, never a made-up ``0``, when there is no datapoint).

The publisher
-------------

Something has to publish the metric every minute. The simplest is a small scheduled
Lambda function that serves every service of the cluster. It only needs the core of
the package (``pip install celery-cloud``, no Celery):

.. literalinclude:: ../examples/ecs/backlog_publisher.py
   :language: python
   :caption: backlog_publisher.py

.. mermaid::

   sequenceDiagram
       participant S as EventBridge Scheduler
       participant L as backlog_publisher (Lambda)
       participant Q as SQS
       participant E as ECS
       participant C as CloudWatch
       participant A as Application Auto Scaling
       S->>L: every minute, EVENT
       L->>Q: GetQueueAttributes (each queue)
       L->>E: DescribeServices (runningCount)
       L->>C: PutMetricData BacklogPerTask
       A->>C: reads the metric
       A->>E: UpdateService desiredCount

Alternatively run :func:`~celery_cloud.queues.publish_backlog` in a loop in a
sidecar container of each service; it is one more container per service, so the
scheduled function is the default.

The scaling policy
------------------

A *target tracking* policy keeps the metric around a target value:

.. literalinclude:: ../examples/ecs/scaling-policy.json
   :language: json
   :caption: scaling-policy.json

Choosing the target: with ``include_in_flight=True`` a busy task always has its
``concurrency`` messages in flight, so the target must be **above the concurrency of
one task** (here concurrency 2, target 6: two running and about four waiting per
task). A lower target makes the service grow as soon as any task is busy.

* ``ScaleInCooldown`` longer than ``ScaleOutCooldown``: scale out fast, in slowly.
* Set ``MinCapacity`` to 1 if the first task must start without delay. Target
  tracking is not reliable when scaling from 0; to allow 0 tasks add a step scaling
  policy on the same metric for the 0 → 1 step.
* A stopped task gives its unfinished tasks back (see :doc:`ecs-shutdown`); ECS
  *task scale-in protection* can keep a task alive while it works on something that
  must not be interrupted.

The commands to create the function, the schedule and the policy are in
:doc:`../infrastructure/ecs-autoscaling`.
