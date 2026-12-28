FROM apache/airflow:3.4.1-python3.12
COPY --chown=airflow:root ingest /opt/adops/ingest
# Pinning airflow stops pip from up/downgrading it while resolving our deps.
RUN pip install --no-cache-dir "apache-airflow==3.4.1" /opt/adops/ingest
