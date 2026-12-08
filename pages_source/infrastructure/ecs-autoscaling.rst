ECS worker autoscaling
======================

Three pieces scale a worker service on its backlog (see
:doc:`../user-guide/ecs-autoscaling`): a Lambda function that publishes the metric,
a schedule that invokes it every minute, and a target tracking policy on the metric.

.. mermaid::

   graph LR
       Sch["EventBridge Scheduler<br/>rate(1 minute)"]
       Fn["backlog publisher<br/>(Lambda, celery-cloud core)"]
       CW["CloudWatch<br/>Platform/Workers BacklogPerTask"]
       Pol["Target tracking policy"]
       Svc["ECS service"]
       Sch --> Fn --> CW --> Pol --> Svc

The publisher function
----------------------

Package ``backlog_publisher.py`` (see :doc:`../user-guide/ecs-autoscaling`) with the
core of ``celery-cloud``; it does not need Celery:

.. code-block:: bash

   mkdir build && pip install --target build celery-cloud
   cp backlog_publisher.py build/ && (cd build && zip -qr ../publisher.zip .)

   aws lambda create-function --region $AWS_REGION \
     --function-name backlog-publisher --runtime python3.12 \
     --handler backlog_publisher.handler --zip-file fileb://publisher.zip \
     --timeout 30 --memory-size 128 \
     --role arn:aws:iam::$ACCOUNT_ID:role/backlog-publisher

Its role needs:

.. code-block:: json

   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": "sqs:GetQueueAttributes",
        "Resource": "arn:aws:sqs:eu-west-1:123456789012:*"},
       {"Effect": "Allow", "Action": "ecs:DescribeServices",
        "Resource": "arn:aws:ecs:eu-west-1:123456789012:service/platform/*"},
       {"Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*",
        "Condition": {"StringEquals": {"cloudwatch:namespace": "Platform/Workers"}}}
     ]
   }

plus ``AWSLambdaBasicExecutionRole`` for its logs. Add ``cloudwatch:GetMetricData``
only if you also call :func:`~celery_cloud.queues.oldest_message_age` from it.

The schedule
------------

The input of the schedule is the ``EVENT`` of the example, one target per service.
Build the target of the schedule from it (``AWS_REGION`` and ``ACCOUNT_ID`` as in the
conventions of :doc:`../infrastructure`):

.. code-block:: bash

   python - > target.json <<'PY'
   import json, os
   import backlog_publisher as p
   region, account = os.environ["AWS_REGION"], os.environ["ACCOUNT_ID"]
   print(json.dumps({
       "Arn": f"arn:aws:lambda:{region}:{account}:function:backlog-publisher",
       "RoleArn": f"arn:aws:iam::{account}:role/scheduler-invoke-publisher",
       "Input": json.dumps(p.EVENT),
   }))
   PY

   aws scheduler create-schedule --region $AWS_REGION \
     --name backlog-publisher --schedule-expression "rate(1 minute)" \
     --flexible-time-window Mode=OFF --target file://target.json

The scheduler role needs ``lambda:InvokeFunction`` on the function (see
:doc:`periodic-tasks` for the same pattern).

The scaling policy
------------------

Register the service as a scalable target, then attach the policy:

.. code-block:: bash

   aws application-autoscaling register-scalable-target --region $AWS_REGION \
     --service-namespace ecs --resource-id service/platform/billing-worker \
     --scalable-dimension ecs:service:DesiredCount --min-capacity 1 --max-capacity 6

   aws application-autoscaling put-scaling-policy --region $AWS_REGION \
     --cli-input-json file://scaling-policy.json

.. literalinclude:: ../examples/ecs/scaling-policy.json
   :language: json
   :caption: scaling-policy.json

Alarm on missing data
---------------------

If the publisher stops, the metric stops and the service stays at its current size.
Add an alarm that fires on missing data:

.. code-block:: bash

   aws cloudwatch put-metric-alarm --region $AWS_REGION \
     --alarm-name billing-worker-backlog-missing \
     --namespace Platform/Workers --metric-name BacklogPerTask \
     --dimensions Name=ClusterName,Value=platform Name=ServiceName,Value=billing-worker \
     --statistic SampleCount --period 300 --evaluation-periods 1 \
     --threshold 1 --comparison-operator LessThanThreshold \
     --treat-missing-data breaching

.. note::

   The commands follow the AWS documentation but have not been run against a real
   account while writing this guide.
