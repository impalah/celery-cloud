# Image of the ECS worker. Build it for both architectures (Graviton and x86):
#   docker buildx build --platform linux/amd64,linux/arm64 -t <repository>:<tag> --push .
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 worker
WORKDIR /app

# Pin the version your project tested (uv / pip-tools lock file in a real project)
RUN pip install --no-cache-dir "celery-cloud[ecs]>=0.3,<0.4"

COPY celery_app.py tasks.py ./

USER worker

# ECS stops containers with SIGTERM: remapped to SIGQUIT, Celery runs the soft
# shutdown (worker_soft_shutdown_timeout) instead of waiting forever
ENV REMAP_SIGTERM=SIGQUIT

CMD ["celery", "--app", "celery_app", "worker", "--queues", "default", \
     "--concurrency", "2", "--loglevel", "INFO"]
