# S3 Swarm Command — Production Container Image (Python 3.12-slim)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY libs/auth-guard-py /auth-guard-py
COPY services/s3-swarm-command/pyproject.toml services/s3-swarm-command/requirements.txt ./
COPY services/s3-swarm-command/app ./app
COPY services/s3-swarm-command/config ./config
COPY services/s3-swarm-command/alembic.ini ./
COPY services/s3-swarm-command/alembic ./alembic

RUN pip install --upgrade pip && pip install --no-cache-dir /auth-guard-py && pip install -r requirements.txt

EXPOSE 8003

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8003"]
