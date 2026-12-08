ECS worker toolkit
==================

``celery_cloud.ecs`` needs the ``ecs`` extra (``pip install "celery-cloud[ecs]"``).
Import from the package; the submodules are documented below. See
:doc:`../ecs-workers` for the guides.

.. automodule:: celery_cloud.ecs
   :no-members:

Configuration
-------------

.. automodule:: celery_cloud.ecs.config
   :members:
   :show-inheritance:
   :exclude-members: model_config

Heartbeat and health check
--------------------------

.. automodule:: celery_cloud.ecs.heartbeat
   :members:
   :show-inheritance:
   :exclude-members: name, requires

.. automodule:: celery_cloud.ecs.healthcheck
   :members:

Shutdown
--------

.. automodule:: celery_cloud.ecs.shutdown
   :members:
