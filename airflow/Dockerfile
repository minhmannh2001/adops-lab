FROM apache/airflow:3.4.1-python3.12
COPY --chown=airflow:root ingest /opt/adops/ingest
COPY --chown=airflow:root rules /opt/adops/rules
# Pinning airflow stops pip from up/downgrading it while resolving our deps.
RUN pip install --no-cache-dir "apache-airflow==3.4.1" /opt/adops/ingest /opt/adops/rules
# dbt pins many libraries, so it gets its own venv instead of sharing Airflow's.
RUN python -m venv /home/airflow/dbt-venv && /home/airflow/dbt-venv/bin/pip install --no-cache-dir "dbt-core==1.12.8" "dbt-clickhouse==1.10.4"
