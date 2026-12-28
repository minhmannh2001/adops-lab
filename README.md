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

- **Accounts:** 3 accounts, 48 ads. Two Google customers, `1112223333` and `4445556666`; one Meta account, `act_7778889999`.
- **Ads that never convert:** the first ad of the first campaign in each account (`...-c1-a1`) spends money but never converts, so its CPA is undefined.
- **Google endpoint:** `POST /v18/customers/{id}/googleAds:search` with body `{query, pageSize, pageToken}`.
  - Only the `segments.date BETWEEN '...' AND '...'` part of the query is read.
  - Cost comes in `costMicros`. Like the real API, int64 fields are JSON strings.
- **Meta endpoints (async insights report):**
  - Flow: `POST /v21.0/{act_id}/insights` returns a `report_run_id`; `GET /v21.0/{run_id}` returns its status; when the status is `Job Completed`, `GET /v21.0/{run_id}/insights?limit=&after=` returns the rows, paged by cursor.
  - Every number is a string, and `spend` is in yen (no micros).
  - Conversions come in `actions[]`. Only `purchase` counts. An ad without purchases has no `purchase` entry at all.
- **Injected faults:** both are set when the stack starts, e.g. `FAIL_RATE=0.3 RATE_LIMIT=3 docker compose up -d --wait fake-ads`.
  - `FAIL_RATE`: the share of calls answered with HTTP 500.
  - `RATE_LIMIT`: calls per second per account. Over the limit the answer is 429 with `Retry-After`.
  - `JOB_POLLS` (2 in compose, 0 in tests): how many status checks answer `Job Running` before a Meta report job completes.
  - With a rate limit set, every response carries `X-Quota-Usage` (percent of this second's quota used, similar to Meta's usage header).

## Ingest (Google, Meta)

Fetches one account and one day from fake-ads, saves the raw JSON to S3, then upserts into ClickHouse. Both platforms go into the same table.

```bash
cd ingest
uv run python -m adops_ingest google 1112223333 2026-12-01
uv run python -m adops_ingest meta act_7778889999 2026-12-01
```

- **Platforms:** registered in `adops_ingest/platforms.py`. Adding a platform means writing an adapter (`platform`, `fetch_raw`, `normalize`) and registering it there; the CLI, pipeline and warehouse do not change.
- **Meta adapter:** creates the report job, polls it every 2 s (`meta report job` span, with the number of polls), and gives up with `ReportJobError` if the job fails or takes longer than 300 s. Then it follows the `after` cursors.

- **Raw:** `s3://raw/google/acc=<id>/date=<day>/run=<ts>-<id>.json`. Each run writes a new object and old ones are never overwritten, so any day can be re-parsed without calling the API.
- **Warehouse:** `adops.ad_stats_daily` uses `ReplacingMergeTree(loaded_at)` keyed on (platform, account, ad, day).
  - Running a day twice adds a newer version of each row. Read with `FINAL` to see one row per ad.
  - Without `FINAL`, rows can show up twice until ClickHouse merges them in the background.
- **Resilience (`ResilientHttp`):** every API call goes through it.
  - Retries 5xx, 429 and timeouts. On 429 it waits for `Retry-After`; otherwise it backs off exponentially with jitter (0.5 s, 1 s, 2 s… capped at 8 s), up to 5 attempts.
  - 4xx errors other than 429 are not retried. When it gives up it raises `ApiError` with the status and the number of attempts.
  - Paces itself with a token bucket per account (`API_RATE_PER_ACCOUNT`, default 2/s), and pauses 1 s when `X-Quota-Usage` reaches 80%.
  - Keep the client rate **below** the platform's limit. A token bucket and a fixed one-second window count differently, so at the same rate a third call can still land in the platform's window.
  - To see retries, run ingest with small pages: `PAGE_SIZE=2`.
- **Telemetry:**
  - Spans are sent to `http://localhost:4318`. In Grafana, go to Explore → Tempo and look for service `adops-ingest`.
  - Each trace has a root `ingest` span with children: the HTTP call to fake-ads, `s3 put` and `clickhouse insert`.
  - Every retry shows up as its own `POST` span.
  - Metric `ads_api_errors_total{status}` (500, 429, transport) is in Prometheus.
  - Logs are JSON on stderr, and each line carries `trace_id`.
- **Configuration (env):** `FAKE_ADS_URL`, `CLICKHOUSE_HOST/PORT/USER/PASSWORD/DB`, `S3_ENDPOINT`, `S3_BUCKET`, `OTLP_ENDPOINT`, `API_RATE_PER_ACCOUNT`, `PAGE_SIZE`. The defaults point at the local compose stack.

## Tests

`make test` runs both test suites. The integration tests need `make up`; each one uses a throwaway ClickHouse database and S3 bucket.

## Notes

- The PRD says MinIO. MinIO stopped publishing images in 2025, so SeaweedFS is used instead. It speaks the same S3 API, so code using boto3 does not change.

## Seed size (decided)

3 accounts, about 50 ads, 60 days.
