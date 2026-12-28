# Ad Ops Lab

A learning project: a small ad-ops platform. It pulls daily ad stats from fake Google/Meta APIs, shows CPA, and runs rules with guardrails. Everything is traced with OpenTelemetry. Runs fully local, no cloud.

The PRD and issues are kept outside this repo: `software-engineer-interview-prep/flinters/adops-lab-prd.md` and `adops-lab-issues/`.

## Requirements

- Docker with at least **8 GB** of memory for the VM. With Airflow the stack uses about 5 GB (ClickHouse ~2 GB, Grafana LGTM ~1 GB, Airflow ~1.5 GB).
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
| Airflow UI | http://localhost:8081 | none (everyone is admin, local only) |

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

Two steps, so each can be retried alone: `fetch_to_raw` (API to S3, returns the raw key) and `load_from_raw` (S3 to ClickHouse). The CLI runs both; Airflow runs them as separate tasks.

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
  - A CLI trace has a root `ingest` span with `fetch raw` (HTTP calls, `s3 put`) and `load raw` (`s3 get`, `clickhouse insert`).
  - Every retry shows up as its own `POST` span.
  - Metric `ads_api_errors_total{status}` (500, 429, transport) is in Prometheus.
  - Logs are JSON on stderr, and each line carries `trace_id`.
- **Configuration (env):** `FAKE_ADS_URL`, `CLICKHOUSE_HOST/PORT/USER/PASSWORD/DB`, `S3_ENDPOINT`, `S3_BUCKET`, `OTLP_ENDPOINT`, `API_RATE_PER_ACCOUNT`, `PAGE_SIZE`. The defaults point at the local compose stack.

## Airflow (daily DAG)

`adops_daily` in `airflow/dags/`: `plan` then `fetch` (one mapped task per account × day) then `load` (one per raw object). Thin layer: the logic is in `adops_ingest` (`planner.plan_jobs`, `pipeline`).

- **Schedule:** `CronDataIntervalTimetable("0 0 * * *", Asia/Tokyo)`. A run covers one JST day and starts when that day ends.
- **The day comes from `data_interval_start`, never `now()`.** Airflow gives it in UTC: the run for Dec 1 JST has `data_interval_start = 2026-11-30T15:00Z`. `plan_jobs` converts to JST before taking the date.
- **Run ids use `run_after` (the interval end)**: `scheduled__2026-12-27T15:00:00+00:00` processes Dec 27 JST. `backfill create --dry-run` also lists `run_after`, not the logical date.
- **Params (run conf):** `account_id` (only this account; unknown ids fail before any API call), `lookback_days` (also refetch the N previous days; default 0 until issue #10).
- **Catchup on**, `start_date` 2026-12-20 JST, `max_active_runs=2`, each task retried 2 times.
- **Logs:** task logs carry `dag_run_id` and `trace_id`; the task's root span `airflow fetch` / `airflow load` has `airflow.dag_run_id`. Our JSON goes to stdout (Airflow files stderr as level=error).
- Image: `apache/airflow:3.4.1` with `adops_ingest` installed; DAG folder mounted, so DAG edits need no rebuild. Ingest code edits need `docker compose build airflow`.

```bash
AF="docker compose exec airflow airflow"
$AF dags unpause adops_daily     # backfills and catchup do not run while paused

# Backfill Dec 1..7 for one account (onboarding): 7 runs, at most 2 at a time
$AF backfill create --dag-id adops_daily --from-date 2026-12-01 --to-date 2026-12-07 \
    --max-active-runs 2 --dag-run-conf '{"account_id": "act_7778889999"}'

# Rerun an old day: clear its run (by logical date = data_interval_start)
$AF tasks clear adops_daily -s 2026-12-02T15:00:00+00:00 -e 2026-12-02T15:00:00+00:00 -y
```

Checked by hand (28/12/2026):
- Backfill above: 7 runs, Dec 1..7 JST, 12 Meta rows each; no Google raw object written, so only that account's API was called. Never more than 2 runs at once.
- Rerunning Dec 3: a second raw object, still 12 rows with `FINAL`.
- Catchup: pause, delete the 2 latest scheduled runs (REST `DELETE /api/v2/dags/adops_daily/dagRuns/{run_id}`), unpause: the scheduler creates both again.

## Tests

`make test` runs both test suites. The integration tests need `make up`; each one uses a throwaway ClickHouse database and S3 bucket.

## Notes

- The PRD says MinIO. MinIO stopped publishing images in 2025, so SeaweedFS is used instead. It speaks the same S3 API, so code using boto3 does not change.

## Seed size (decided)

3 accounts, about 50 ads, 60 days.
