FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY infra/batch/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --uid 10001 --no-create-home worker
COPY src/ingest_transactions.py src/verify_ingestion.py src/transaction_schema.py ./src/
COPY infra/batch/worker.py ./infra/batch/
USER 10001
ENTRYPOINT ["python","-m","infra.batch.worker"]
