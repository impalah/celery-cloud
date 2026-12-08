Queue metrics
=============

``celery_cloud.queues`` is part of the core (it only needs ``boto3``): queue depth,
age of the oldest message and the backlog per task that ECS worker services scale on
(see :doc:`../user-guide/ecs-autoscaling`).

.. automodule:: celery_cloud.queues
   :members:
   :show-inheritance:
