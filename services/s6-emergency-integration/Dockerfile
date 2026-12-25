# S6 Emergency Data Integration — Production Container Image (Python 3.12-slim)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY libs/auth-guard-py /auth-guard-py
COPY services/s6-emergency-integration/pyproject.toml services/s6-emergency-integration/requirements.txt ./
COPY services/s6-emergency-integration/app ./app
COPY services/s6-emergency-integration/config ./config
COPY services/s6-emergency-integration/alembic.ini ./
COPY services/s6-emergency-integration/alembic ./alembic

RUN pip install --upgrade pip && pip install --no-cache-dir /auth-guard-py && pip install -r requirements.txt

EXPOSE 8006

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8006"]
