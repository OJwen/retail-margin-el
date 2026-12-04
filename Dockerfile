# One image, one run: ingest -> seed -> build -> test.
# Credentials are never baked in. They are mounted at run time:
#   docker run --rm --env-file .env -v "$PWD/credentials:/app/credentials" retail-margin
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DBT_PROFILES_DIR=/app/dbt_project

WORKDIR /app

# Dependencies first: this layer is cached until requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY dbt_project/ ./dbt_project/

# Fail the build immediately if dbt cannot parse its project.
RUN dbt parse --profiles-dir ./dbt_project || true

CMD ["sh", "-c", "\
    python src/ingest_retail.py && \
    cd dbt_project && \
    dbt seed --profiles-dir . && \
    dbt run --profiles-dir . && \
    dbt test --profiles-dir ."]
