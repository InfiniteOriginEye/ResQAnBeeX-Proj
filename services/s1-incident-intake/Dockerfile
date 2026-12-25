# S1 Incident Intake & Triage — Production Container Image (Python 3.12-slim)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY libs/auth-guard-py /auth-guard-py
COPY services/s1-incident-intake/pyproject.toml ./
COPY services/s1-incident-intake/app ./app
COPY services/s1-incident-intake/config ./config
COPY services/s1-incident-intake/alembic.ini ./
COPY services/s1-incident-intake/alembic ./alembic

RUN pip install --upgrade pip && pip install --no-cache-dir /auth-guard-py && pip install ".[phase2]"

EXPOSE 8001

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8001"]
