Installation
============

Requirements
------------

* An AWS account with permissions to create an SQS queue, a DynamoDB table, an
  ECR repository, a Lambda function and its IAM role (see :doc:`infrastructure`).
* Python **3.12 or newer** for the runner and for local development.
* For the client application: Celery with the SQS and DynamoDB extras. The
  client does **not** need ``celery-cloud``.

What to install where
---------------------

``celery-cloud`` has a small core and two extras, one per way of running tasks:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Where
     - What to install
   * - Client application (sends tasks, reads results)
     - ``pip install "celery[sqs,dynamodb]"`` (``celery-cloud`` is not needed)
   * - Lambda runner, ready-made container image
     - Nothing: use the published image (see :doc:`infrastructure/runner-image`)
   * - Lambda runner with your own code, or local development
     - ``pip install "celery-cloud[lambda]"``
   * - Celery workers on ECS (see :doc:`ecs-workers`)
     - ``pip install "celery-cloud[ecs]"``
   * - Backlog metric publisher, task decorator only
     - ``pip install celery-cloud`` (the core)

* **The core** (``boto3``, ``pydantic``, ``python-dotenv``): the ``@task`` decorator
  and its exceptions, the Celery message protocol, the client helpers
  (:doc:`api/client`) and the queue metrics (:doc:`api/queues`).
* **[lambda]** adds the runner and its DynamoDB backend (``pynamodb``, ``loguru``,
  ``tenacity``, ``pybreaker``, ``svix-ksuid``). It does **not** install Celery: the
  runner implements the consumer side by itself.
* **[ecs]** adds ``celery[sqs]`` (5.5 or newer) and the worker toolkit
  (:doc:`api/ecs`).

.. warning::

   **Changed in 0.3.0.** Up to 0.2, ``pip install celery-cloud`` installed the
   runner. It now installs only the core: the runner needs
   ``pip install "celery-cloud[lambda]"``. Importing the runner without the extra
   fails with a message that says so. See :doc:`upgrading`.

Install the client
------------------

.. code-block:: bash

   python -m venv .venv
   source .venv/bin/activate
   pip install "celery[sqs,dynamodb]"

or with `uv <https://docs.astral.sh/uv/>`_:

.. code-block:: bash

   uv add "celery[sqs,dynamodb]"

Install the runner library
--------------------------

You need it to run the runner on your machine (tests, debugging) or to build an
image that does not start from the published one:

.. code-block:: bash

   pip install "celery-cloud[lambda]"
   # or
   uv add "celery-cloud[lambda]"

Check the installation:

.. code-block:: bash

   python -c "import celery_cloud.runners.aws_lambda as r; print(r.lambda_handler)"

Install the ECS worker toolkit
------------------------------

In the image of a Celery worker that runs on ECS (see :doc:`ecs-workers`):

.. code-block:: bash

   pip install "celery-cloud[ecs]"
   # or
   uv add "celery-cloud[ecs]"

Check the installation:

.. code-block:: bash

   python -c "import celery_cloud.ecs as e; print(e.configure_sqs_worker)"

Without the extra, the import fails with::

   ImportError: The ECS worker toolkit needs the 'ecs' extra (missing module
   'celery'): pip install 'celery-cloud[ecs]'

Install from source
-------------------

.. code-block:: bash

   git clone https://github.com/impalah/celery-cloud.git
   cd celery-cloud
   uv sync --all-extras   # runtime, both extras and development dependencies
   make check       # lint, types and security scan
   make test        # tests with coverage

Build this documentation
------------------------

.. code-block:: bash

   uv sync --group docs --all-extras   # autodoc imports every module
   make docs          # HTML into docs/
   make docs-serve    # http://localhost:8000

The sources are in ``pages_source/`` and the generated HTML in ``docs/``, which
is what GitHub Pages publishes.

AWS credentials
---------------

Both the client and the runner use the standard AWS credential chain: environment
variables, a shared profile (``AWS_PROFILE``) or an instance/function role. The
runner on Lambda uses its execution role; there is nothing to configure.
