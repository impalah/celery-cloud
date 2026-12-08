"""Send tasks to the ECS workers: a plain Celery client, as with the Lambda runner.

The client does not need celery-cloud: only Celery with the SQS extra
(``pip install "celery[sqs]"``) and the URLs of the queues.
"""

from celery import Celery

ACCOUNT_URL = "https://sqs.eu-west-1.amazonaws.com/123456789012"

app = Celery("billing_client")
app.conf.update(
    broker_url="sqs://",
    task_default_queue="default",
    broker_transport_options={
        "region": "eu-west-1",
        "predefined_queues": {
            "default": {"url": f"{ACCOUNT_URL}/default"},
            "long": {"url": f"{ACCOUNT_URL}/long"},
        },
    },
)

if __name__ == "__main__":
    # by name: the client does not import the worker's code
    app.send_task("tasks.send_invoice", args=[42])
    app.send_task("tasks.rebuild_report", args=["2026-11", 250_000], queue="long")
