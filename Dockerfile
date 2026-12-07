FROM python:3.12-slim

WORKDIR /code

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Migrate, then start the API. $PORT is set by the host.
# scripts/dev_setup.py runs Alembic on PostgreSQL and creates the schema
# directly on SQLite, so the same image works either way.
CMD ["sh", "-c", "python scripts/dev_setup.py && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
