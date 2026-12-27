# Ad Ops Lab

A learning project: a small ad-ops platform. It pulls daily ad stats from fake Google/Meta APIs, shows CPA, and runs rules with guardrails. Everything is traced with OpenTelemetry. Runs fully local, no cloud.

The PRD and issues are kept outside this repo: `software-engineer-interview-prep/flinters/adops-lab-prd.md` and `adops-lab-issues/`.

## Requirements

- Docker with at least **8 GB** of memory for the VM. When Airflow is added (issue #6), the whole stack needs about 6 GB.
- Built and checked on Apple M4 (arm64), 16 GB RAM.

## Run

```bash
make up      # start everything, wait until healthy
make smoke   # check every service answers
make reset   # wipe all data (volumes) and start again
make down    # stop
```

## Local endpoints

| Service | URL | Login (dev only) |
|---|---|---|
| Grafana (traces, logs, metrics) | http://localhost:3000 | admin / admin |
| S3 API (SeaweedFS), bucket `raw` | http://localhost:8333 | no auth, any key works |
| SeaweedFS file browser | http://localhost:8888/buckets/ | none |
| ClickHouse HTTP | http://localhost:8123 | adops / adops |
| Postgres | localhost:5432, db `adops` | adops / adops |
| OTLP | gRPC :4317, HTTP :4318 | none |
| fake-ads (fake Google Ads API) | http://localhost:8080/docs | none |

## fake-ads

A fake ad platform API built on a deterministic generator: the same `FAKE_ADS_SEED` always gives the same numbers.

- **Accounts:** 3 accounts, 48 ads. Two Google customers, `1112223333` and `4445556666`; one Meta account, `act_7778889999` (its endpoints come in issue #5).
- **Ads that never convert:** the first ad of the first campaign in each account (`...-c1-a1`) spends money but never converts, so its CPA is undefined.
- **Google endpoint:** `POST /v18/customers/{id}/googleAds:search` with body `{query, pageSize, pageToken}`.
  - Only the `segments.date BETWEEN '...' AND '...'` part of the query is read.
  - Cost comes in `costMicros`. Like the real API, int64 fields are JSON strings.

## Ingest (Google)

Fetches one account and one day from fake-ads, saves the raw JSON to S3, then upserts into ClickHouse.

```bash
cd ingest
uv run python -m adops_ingest google 1112223333 2026-12-01
```

- **Raw:** `s3://raw/google/acc=<id>/date=<day>/run=<ts>-<id>.json`. Each run writes a new object and old ones are never overwritten, so any day can be re-parsed without calling the API.
- **Warehouse:** `adops.ad_stats_daily` uses `ReplacingMergeTree(loaded_at)` keyed on (platform, account, ad, day).
  - Running a day twice adds a newer version of each row. Read with `FINAL` to see one row per ad.
  - Without `FINAL`, rows can show up twice until ClickHouse merges them in the background.
- **Telemetry:**
  - Spans are sent to `http://localhost:4318`. In Grafana, go to Explore → Tempo and look for service `adops-ingest`.
  - Each trace has a root `ingest` span with children: the HTTP call to fake-ads, `s3 put` and `clickhouse insert`.
  - Logs are JSON on stderr, and each line carries `trace_id`.
- **Configuration (env):** `FAKE_ADS_URL`, `CLICKHOUSE_HOST/PORT/USER/PASSWORD/DB`, `S3_ENDPOINT`, `S3_BUCKET`, `OTLP_ENDPOINT`. The defaults point at the local compose stack.

## Tests

`make test` runs both test suites. The integration tests need `make up`; each one uses a throwaway ClickHouse database and S3 bucket.

## Notes

- The PRD says MinIO. MinIO stopped publishing images in 2025, so SeaweedFS is used instead. It speaks the same S3 API, so code using boto3 does not change.

## Seed size (decided)

3 accounts, about 50 ads, 60 days.
