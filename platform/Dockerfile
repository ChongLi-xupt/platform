ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}
ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 \
    EDGE_DATA_DIR=/data/runs EDGE_REPORT_PATH=/data/verification_report.json OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /app/platform
COPY platform/requirements.txt ./
RUN pip install --no-cache-dir --index-url ${PIP_INDEX_URL} -r requirements.txt \
    && groupadd --gid 10001 edge \
    && useradd --uid 10001 --gid edge --no-create-home edge \
    && mkdir -p /data/runs && chown -R edge:edge /data
COPY platform/ ./
COPY core/ /app/core/
COPY experiments/ /app/experiments/
COPY LICENSE /app/LICENSE
USER edge
EXPOSE 8765
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health',timeout=2).read()"
CMD ["python", "server.py", "--host", "0.0.0.0"]
