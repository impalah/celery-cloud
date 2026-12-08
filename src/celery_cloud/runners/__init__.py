"""The AWS Lambda runner (extra ``lambda``)."""

from celery_cloud._extras import require

require("lambda", "pynamodb", "pybreaker", "tenacity", "ksuid", "loguru")
