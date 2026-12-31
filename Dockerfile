FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./

RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir ".[workflow,postgres-checkpoint]"

RUN groupadd --system harness && useradd --system --gid harness --home-dir /app harness
USER harness

EXPOSE 8000
CMD ["uvicorn", "harness.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "src"]
