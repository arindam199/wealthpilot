FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY data/ ./data/
COPY src/ ./src/
COPY tests/ ./tests/
COPY dashboard/dist/ ./dashboard/dist/
COPY README.md SUBMISSION.md ./

EXPOSE 8000

CMD ["sh", "-c", "pytest -q && python -m src.main simulate --days 504 && uvicorn src.main:app --host 0.0.0.0 --port 8000"]
