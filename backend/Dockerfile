FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./

RUN useradd --create-home appuser
USER appuser

ENV PORT=8000
# Fallback only: this file is lost on restart. Set DATABASE_URL to Postgres to keep data.
ENV DATABASE_URL=sqlite:////tmp/factory.db
EXPOSE 8000

# Each open dashboard holds a thread for live updates, up to 10 per process (see live.py).
# --preload creates the tables and seeds once, before the worker processes start.
CMD ["sh", "-c", "exec gunicorn --preload --workers 2 --threads 16 --bind 0.0.0.0:${PORT} 'main:create_app()'"]
