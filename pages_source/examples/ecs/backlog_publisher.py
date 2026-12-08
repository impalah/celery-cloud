"""Lambda function that publishes the backlog per task of the worker services.

It only needs the core of the package (``pip install celery-cloud``, no Celery).
Handler: ``backlog_publisher.handler``. An EventBridge Scheduler schedule invokes
it every minute with ``EVENT`` as input; one function serves every service.
"""

from celery_cloud.queues import publish_backlog_handler as handler

ACCOUNT_URL = "https://sqs.eu-west-1.amazonaws.com/123456789012"

#: Input of the schedule (JSON): one target per ECS service
EVENT = {
    "targets": [
        {
            "cluster": "platform",
            "service": "billing-worker",
            "queue_urls": [f"{ACCOUNT_URL}/default"],
            "namespace": "Platform/Workers",
        },
        {
            "cluster": "platform",
            "service": "billing-worker-long",
            "queue_urls": [f"{ACCOUNT_URL}/long"],
            "namespace": "Platform/Workers",
        },
    ]
}

__all__ = ["EVENT", "handler"]
