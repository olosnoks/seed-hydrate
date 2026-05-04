FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl wget ca-certificates gnupg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN python -m camoufox fetch

COPY src/ ./src/

RUN mkdir -p /app/data /app/sessions

CMD ["sh", "-c", "find /app/sessions -name 'SingletonLock' -delete 2>/dev/null || true && python -u -m src.main"]
