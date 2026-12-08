Upgrading to 0.3
================

0.3.0 splits ``celery-cloud`` into a core and two extras, and adds a toolkit for
Celery workers on ECS. The Lambda runner itself does not change: its behaviour,
settings and messages are the same as in 0.2.

What changed
------------

.. list-table::
   :header-rows: 1
   :widths: 35 30 35

   * - You install
     - 0.2
     - 0.3
   * - ``pip install celery-cloud``
     - The Lambda runner and all its dependencies
     - Only the core: ``@task``, exceptions, protocol, client helpers, queue metrics
   * - ``pip install "celery-cloud[lambda]"``
     - (did not exist)
     - The Lambda runner, as in 0.2
   * - ``pip install "celery-cloud[ecs]"``
     - (did not exist)
     - Celery 5.5+ and the ECS worker toolkit (:doc:`ecs-workers`)

Why: a Celery worker on ECS, a client application or a small metrics function do
not need PynamoDB, loguru or the circuit breaker of the runner, and the runner does
not need Celery. Each installation now carries only what it uses.

Python has no "default extras", so the change cannot be made compatible: whoever
installed the runner with ``pip install celery-cloud`` has to add ``[lambda]``.

How to upgrade the runner
-------------------------

* **Published image** (``public.ecr.aws/e2b2x4l7/celery-cloud/lambda-runner``):
  nothing changes for the tags already published; each one contains its own copy of
  the package with all its dependencies. **There is no 0.3.0 image yet**: to run
  0.3.0, build the image from the repository ``Dockerfile``, which installs the
  ``lambda``, ``msgpack`` and ``yaml`` extras (see "Build the base image yourself"
  in :doc:`infrastructure/runner-image`).
* **requirements.txt / pyproject.toml**: replace ``celery-cloud`` with
  ``celery-cloud[lambda]``:

  .. code-block:: text

     celery-cloud[lambda]>=0.3,<0.4

* **uv**:

  .. code-block:: bash

     uv remove celery-cloud && uv add "celery-cloud[lambda]"

* **Your own Dockerfile** that runs ``pip install celery-cloud``: add the extra;
  if it exports a lock file with ``uv export``, add ``--extra lambda``.

If you do not upgrade
---------------------

The runner fails when it is imported, before handling any message, with::

   ImportError: The Lambda runner needs the 'lambda' extra (missing module
   'pynamodb'): pip install 'celery-cloud[lambda]'

To stay on the previous behaviour until you can change the installation, pin
``celery-cloud<0.3``.

Unchanged
---------

* Client applications: they never needed ``celery-cloud``; those that use
  :func:`celery_cloud.client.install` keep working with the core.
* Task code: ``from celery_cloud import task, Retry, Ignore, Reject`` is part of the
  core. Tasks that log with ``celery_cloud.logging.logger`` run inside the runner,
  which has the ``lambda`` extra.
* Environment variables, the DynamoDB item format and the published Terraform
  modules.
