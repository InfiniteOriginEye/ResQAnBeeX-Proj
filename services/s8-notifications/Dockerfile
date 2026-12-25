# S8 Notification Service — Production Container Image (Python 3.12-slim)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY libs/auth-guard-py /auth-guard-py
COPY services/s8-notifications/pyproject.toml services/s8-notifications/requirements.txt ./
COPY services/s8-notifications/app ./app
COPY services/s8-notifications/alembic.ini ./
COPY services/s8-notifications/alembic ./alembic

RUN pip install --upgrade pip && pip install --no-cache-dir /auth-guard-py && pip install -r requirements.txt

EXPOSE 8008

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8008"]
