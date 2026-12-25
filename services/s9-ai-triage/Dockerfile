# S9 AI/ML Triage — Production Container Image (Python 3.12-slim)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml requirements.txt ./
COPY app ./app
COPY config ./config
COPY ml ./ml
COPY alembic.ini ./
COPY alembic ./alembic

RUN pip install --upgrade pip && pip install -r requirements.txt && test -f ml/model.joblib

EXPOSE 8009

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8009"]
