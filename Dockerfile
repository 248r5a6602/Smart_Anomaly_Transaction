FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    SMART_ANOMALY_STATE_DIR=/var/lib/smart-anomaly
WORKDIR /app
COPY infra/runtime-requirements.txt /tmp/runtime-requirements.txt
RUN python -m pip install --only-binary=:all: --no-cache-dir -r /tmp/runtime-requirements.txt \
    && groupadd --gid 10001 analyst \
    && useradd --no-create-home --uid 10001 --gid 10001 analyst \
    && install -d -o analyst -g analyst -m 0700 /var/lib/smart-anomaly
COPY src/local_api.py src/operations.py src/
COPY dashboard/ dashboard/
COPY models/runs/ models/runs/
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD ["python", "-c", "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3))['models_loaded']==5"]
CMD ["python", "-m", "src.local_api", "--host", "0.0.0.0", "--port", "8000"]
