FROM python:3.12-slim AS base

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./

RUN useradd --create-home appuser


# Used by docker compose only: the simulated cameras, the Kafka consumer and the load test.
FROM base AS pipeline
COPY requirements-kafka.txt .
RUN pip install --no-cache-dir -r requirements-kafka.txt
USER appuser
CMD ["python", "kafka_consumer.py"]


# The API. It stays last, because a plain "docker build" makes the last stage.
FROM base AS api
USER appuser

ENV PORT=8000
# Fallback only: this file is lost on restart. Set DATABASE_URL to Postgres to keep data.
ENV DATABASE_URL=sqlite:////tmp/factory.db
EXPOSE 8000

# Each open dashboard holds a thread for live updates, up to 10 per process (see live.py).
# --preload creates the tables and seeds once, before the worker processes start.
CMD ["sh", "-c", "exec gunicorn --preload --workers 2 --threads 16 --bind 0.0.0.0:${PORT} 'main:create_app()'"]
