ECS worker service
==================

The AWS pieces of a Celery worker on ECS (see :doc:`../ecs-workers`): the image,
the task role, the task definition and the service. The queues are ordinary SQS
queues (see :doc:`sqs-queue`) with a ``VisibilityTimeout`` above their longest
task.

.. mermaid::

   graph LR
       ECR["ECR repository<br/>worker image (amd64 + arm64)"]
       TD["Task definition<br/>healthCheck · stopTimeout · REMAP_SIGTERM"]
       Role["Task role<br/>SQS of its queues"]
       Svc["ECS service<br/>desired count by autoscaling"]
       Q["SQS queues + DLQ"]
       ECR --> TD
       Role --> TD
       TD --> Svc
       Svc -- "receive / delete" --> Q

The image
---------

.. literalinclude:: ../examples/ecs/Dockerfile
   :language: docker
   :caption: Dockerfile

Build it for both architectures, so the service can run on Graviton (cheaper) or
x86 capacity without a second image:

.. code-block:: bash

   aws ecr create-repository --repository-name billing-worker --region $AWS_REGION
   aws ecr get-login-password --region $AWS_REGION | docker login --username AWS \
     --password-stdin $ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com
   docker buildx build --platform linux/amd64,linux/arm64 \
     -t $ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/billing-worker:1 --push .

The task role
-------------

The worker reads the queues through the **task role**: no access keys in the image,
the environment or the broker URL. With ``predefined_queues`` the worker does not
list or create queues, so these actions are enough:

.. code-block:: json

   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "ConsumeItsQueues",
         "Effect": "Allow",
         "Action": [
           "sqs:ReceiveMessage",
           "sqs:DeleteMessage",
           "sqs:ChangeMessageVisibility",
           "sqs:GetQueueAttributes",
           "sqs:GetQueueUrl",
           "sqs:SendMessage"
         ],
         "Resource": [
           "arn:aws:sqs:eu-west-1:123456789012:default",
           "arn:aws:sqs:eu-west-1:123456789012:long"
         ]
       }
     ]
   }

``sqs:SendMessage`` is only needed if tasks send other tasks (retries with
``countdown``, canvas). Add the permissions of the result backend and of whatever
your tasks use.

.. code-block:: bash

   aws iam create-role --role-name billing-worker-task \
     --assume-role-policy-document '{"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
       "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole"}]}'
   aws iam put-role-policy --role-name billing-worker-task \
     --policy-name queues --policy-document file://worker-queues-policy.json

The task definition
-------------------

.. literalinclude:: ../examples/ecs/task-definition.json
   :language: json
   :caption: task-definition.json

* ``healthCheck``: the heartbeat check (see :doc:`../user-guide/ecs-health`).
* ``stopTimeout`` 120 and ``REMAP_SIGTERM=SIGQUIT``: the soft shutdown (see
  :doc:`../user-guide/ecs-shutdown`); the app uses ``shutdown_budget(120)``.
* ``runtimePlatform`` ``ARM64`` on Fargate; on EC2 capacity the instance type decides.
* The example targets Fargate (``awsvpc``); on EC2 capacity providers ``bridge``
  networking and ``EC2`` compatibility work the same for a worker, which receives no
  connections.

.. code-block:: bash

   aws ecs register-task-definition --region $AWS_REGION \
     --cli-input-json file://task-definition.json

The service
-----------

One service per group of queues with similar tasks (one for ``default``, one for
``long``), each with its own command (``--queues``), concurrency and scaling:

.. code-block:: bash

   aws ecs create-service --region $AWS_REGION \
     --cluster platform --service-name billing-worker \
     --task-definition billing-worker --desired-count 1 \
     --capacity-provider-strategy capacityProvider=FARGATE_SPOT,weight=1 \
     --network-configuration "awsvpcConfiguration={subnets=[subnet-0abc],securityGroups=[sg-0abc]}"

Workers survive interruptions by design (see :doc:`../user-guide/ecs-shutdown`), so
Fargate Spot is a good fit for them.

The autoscaling of the service is in :doc:`ecs-autoscaling`.

.. note::

   The commands follow the AWS documentation but have not been run against a real
   account while writing this guide; the JSON documents are validated against the
   AWS API model by the test suite.
