FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY libs/auth-guard-py /auth-guard-py
COPY services/s4s5-drone-stack/requirements.txt .
RUN pip install --no-cache-dir /auth-guard-py && pip install --no-cache-dir -r requirements.txt

COPY services/s4s5-drone-stack/alembic.ini .
COPY services/s4s5-drone-stack/alembic ./alembic
COPY services/s4s5-drone-stack/app ./app

EXPOSE 8004

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8004"]
