FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

COPY pyproject.toml README.md ./
COPY wattwise ./wattwise

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir ".[gcp]"

EXPOSE 8080

CMD ["adk", "api_server", "--host", "0.0.0.0", "--port", "8080", "wattwise"]
