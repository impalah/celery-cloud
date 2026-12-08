"""A project that already has its own SQS transport options keeps them.

configure_sqs_worker merges: the extra keys of the project (an STS role here)
and the options of a queue (a backoff policy) stay, the new queue is added.
"""

from celery import Celery

from celery_cloud.ecs import QueueSpec, configure_sqs_worker

ACCOUNT_URL = "https://sqs.eu-west-1.amazonaws.com/123456789012"

app = Celery("billing")
app.conf.broker_transport_options = {
    "region": "eu-west-1",
    "sts_role_arn": "arn:aws:iam::123456789012:role/billing-queues",
    "predefined_queues": {
        "default": {
            "url": f"{ACCOUNT_URL}/default",
            "backoff_policy": {1: 10, 2: 20, 3: 40},
            "backoff_tasks": ["tasks.send_invoice"],
        },
    },
}

configure_sqs_worker(
    app,
    region="eu-west-1",
    queues={
        "default": QueueSpec(url=f"{ACCOUNT_URL}/default"),
        "long": QueueSpec(url=f"{ACCOUNT_URL}/long"),
    },
)

if __name__ == "__main__":
    from pprint import pprint

    pprint(app.conf.broker_transport_options)
    # {'predefined_queues': {'default': {'backoff_policy': {1: 10, 2: 20, 3: 40},
    #                                    'backoff_tasks': ['tasks.send_invoice'],
    #                                    'url': '.../default'},
    #                        'long': {'url': '.../long'}},
    #  'region': 'eu-west-1',
    #  'sts_role_arn': 'arn:aws:iam::123456789012:role/billing-queues',
    #  'wait_time_seconds': 20}
