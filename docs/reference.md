# Ad Ops Lab: component reference

How each part works and why, with the gotchas met while building it. Start with the [README](../README.md) to run the stack; come here when you want the details of one component.

Contents: [fake-ads](#fake-ads) · [Ingest](#ingest-google-meta) · [Airflow](#airflow-daily-dag) · [dbt](#dbt-staging--fact--mart) · [Dashboard](#dashboard-api--react) · [Rules](#rules--proposals-rules-package-adops_rules) · [Executor](#approve--executor-adops_rulesexecutorpy-compose-service-executor) · [Re-parse](#re-parse-from-raw-16) · [Observability](#observability-grafana-dashboard-logs-in-loki-17)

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
- **Late conversions:** a day's conversions show up over time, as of "today" (JST). The reported share is front-loaded and reaches 100% after 28 days for Meta and 14 days for Google, then never changes. Example, a Meta ad with 10 final CV: 0 on day 0, 2 after 3 days, 6 after 10 days, 10 from day 28.
  - Move time for a demo: `curl -X PUT localhost:8080/_fake/today -H 'Content-Type: application/json' -d '{"date": "2026-12-29"}'`; `{"date": null}` goes back to the real date. Or start with `FAKE_TODAY=2026-12-29`.
  - Tests pin "today" to 2030-01-01 (every conversion in), so results do not depend on the run date.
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

`adops_daily` in `airflow/dags/`: `plan` → `fetch` (one mapped task per account × day) → `load` (one per raw object) → `dbt_run` → `dbt_test` → `evaluate_rules`. Thin layer: the logic is in `adops_ingest` (`planner.plan_jobs`, `pipeline`) and `dbt/`.

- **Schedule:** `CronDataIntervalTimetable("0 0 * * *", Asia/Tokyo)`. A run covers one JST day and starts when that day ends.
- **The day comes from `data_interval_start`, never `now()`.** Airflow gives it in UTC: the run for Dec 1 JST has `data_interval_start = 2026-11-30T15:00Z`. `plan_jobs` converts to JST before taking the date.
- **Run ids use `run_after` (the interval end)**: `scheduled__2026-12-27T15:00:00+00:00` processes Dec 27 JST. `backfill create --dry-run` also lists `run_after`, not the logical date.
- **Manual runs** (`airflow dags trigger` without `--logical-date`) have no data interval in Airflow 3; they process the last finished JST day before the trigger time (`run_after - 1 day`).
- **dbt tasks:** `dbt_run` then `dbt_test` (data tests only; unit tests run in `make test`). One at a time across runs, since dbt rebuilds whole tables. `dbt_test` is never retried. If it fails, `evaluate_rules` ends `upstream_failed` and does not run. dbt lives in its own venv in the image; the `dbt/` folder is mounted.
- **Params (run conf):** `account_id` (only this account; unknown ids fail before any API call), `lookback_days` (refetch the N previous days too).
- **Lookback (late conversions):** by default each run refetches Meta's last 28 days and Google's last 14 (`planner.LOOKBACK_DAYS`): 29 + 15 + 15 = 59 fetch tasks per daily run. Newer loads win in `fct_ad_daily`, so old days' CV is updated without duplicate rows. **Backfills pass `lookback_days: 0`**, or a 7-day backfill becomes 7 × 29 Meta fetches.
- **Catchup on**, `start_date` 2026-12-20 JST, `max_active_runs=2`, each task retried 2 times.
- **Logs:** task logs carry `dag_run_id` and `trace_id`; the task's root span `airflow fetch` / `airflow load` has `airflow.dag_run_id`. Our JSON goes to stdout (Airflow files stderr as level=error).
- Image: `apache/airflow:3.4.1` with `adops_ingest` installed; DAG folder mounted, so DAG edits need no rebuild. Ingest code edits need `docker compose build airflow`.

```bash
AF="docker compose exec airflow airflow"
$AF dags unpause adops_daily     # backfills and catchup do not run while paused

# Backfill Dec 1..7 for one account (onboarding): 7 runs, at most 2 at a time
$AF backfill create --dag-id adops_daily --from-date 2026-12-01 --to-date 2026-12-07 \
    --max-active-runs 2 --dag-run-conf '{"account_id": "act_7778889999", "lookback_days": 0}'

# Rerun an old day: clear its run (by logical date = data_interval_start)
$AF tasks clear adops_daily -s 2026-12-02T15:00:00+00:00 -e 2026-12-02T15:00:00+00:00 -y

# Run now for one account (processes yesterday JST)
$AF dags trigger adops_daily -c '{"account_id": "1112223333"}'
```



## dbt (staging → fact → mart)

```bash
cd dbt
uv run dbt build --profiles-dir .            # models + all tests, against the compose ClickHouse
uv run dbt docs generate --profiles-dir . && uv run dbt docs serve --profiles-dir . --port 8082   # lineage graph
```

| Model | Type | Grain | What it does |
|---|---|---|---|
| `stg_ad_stats` | view | one row per load | Renames columns of `adops.ad_stats_daily`: `cost_jpy` → `cost`, `conversions` → `cv` |
| `fct_ad_daily` | table | ad × day | Latest load wins (`ORDER BY loaded_at DESC LIMIT 1 BY key`), so late conversions overwrite old counts |
| `mart_cpa_daily` | table | account × campaign × day | Sums; `cpa = cost / cv`, NULL when cv = 0 |

- **CPA of a group is total cost / total CV**, never the average of ad CPAs. G1 (60,000 yen, 4 CV, CPA 15,000) + G2 (20,000 yen, 10 CV, CPA 2,000): campaign CPA is 80,000 / 14 ≈ 5,714, not 8,500.
- **Why not `FINAL` in the fact:** dbt unit tests swap inputs for literal rows, and `FINAL` only works on real tables.
- **Tests.**
  - Unit tests (`models/marts/marts.yml`, fixed input rows → expected rows): CPA and NULL, latest load wins, campaign CPA is not an average.
  - Data tests on real rows: not_null on keys, one row per key, clicks ≤ impressions, cost ≥ 0 (`tests/`).
- **ClickHouse gotchas found here.**
  - A select alias hides the column of the same name: after `sum(cv) as cv`, writing `sum(cv)` again means `sum(sum(cv))` and fails. The CPA line uses the aliases (`cost / cv`).
  - In unit tests, a YAML `null` is cast to the column type and becomes 0, so a CPA of 0 would pass. The NULL case is written as SQL (`format: sql`) instead.
- Unit tests need empty copies of the models (`dbt run --empty`). `make test` builds them in schema `adops_ci` (target `ci`) so the real tables are not emptied.
- Full rebuild each run (~450 fact rows now); switch to incremental when it gets slow.


## Dashboard (API + React)

- **API** (`api/`, FastAPI, host port 8090 because 8000 is often taken):
  - `GET /api/accounts`: accounts found in `fct_ad_daily`.
  - `GET /api/accounts/{id}/cpa?start=YYYY-MM-DD&end=YYYY-MM-DD&group_by=ad|campaign|day`: totals and `rows` (one per ad, campaign or day; default `ad`), plus `data_as_of` (latest `loaded_at` of that account, with its timezone).
  - `group_by=day` returns every day of the range, empty days included (cost 0, `cpa: null`), via ClickHouse `ORDER BY day WITH FILL`. A chart gets exactly one point per day.
  - All groupings read `fct_ad_daily` through one query; the GROUP BY columns come from a fixed map, never from user text. `mart_cpa_daily` is not read by the API.
  - Reads `fct_ad_daily` and sums over the range first, then divides: `cpa = round(cost / cv)`, `null` when cv = 0. A per-range CPA cannot be precomputed in dbt; `cpa()` in `adops_api/app.py` is the one place it is divided.
  - Money is integer yen. `start` after `end` gives 400, a range over 366 days gives 400, an account with no rows gives 404, an unknown `group_by` gives 422.
  - Traces: FastAPI auto-instrumentation (HTTP span) plus a `clickhouse <name>` span per query, service `adops-api`. Telemetry comes from the shared helper in `adops_ingest.telemetry`.
- **Web** (`web/`, React + Vite + TypeScript): account picker, date range (native date inputs), grouping (ad / campaign / day), totals, two daily charts (cost bars, CPA line; Recharts), table, "Dữ liệu cập nhật đến … (JST)". CPA `null` shows "—". In compose it is a static build behind nginx, which forwards `/api` to the API (same origin, no CORS). nginx looks `api` up through Docker DNS on each request (`resolver 127.0.0.11`): with a fixed `proxy_pass http://api:8000` it kept the IP from its own start, and every API rebuild left the dashboard empty (502) until `web` restarted. For UI work: `cd web && npm run dev` (Vite proxies `/api` to localhost:8090).
- **Charts:** two charts side by side sharing the day axis, never one chart with two y-axes. Days without CV are a gap in the CPA line (`connectNulls=false`), not a 0; dots keep a lone day visible.
- **Gotchas found here.**
  - One clickhouse-connect client with a session refuses concurrent queries, and FastAPI runs sync endpoints in a thread pool. The dashboard fires two requests at once, so the API client has sessions off (`clickhouse_client()`).
  - The table must use the grouping of the response it shows, not the select: right after a switch, old ad rows under campaign columns share React keys and leave stale rows. Older responses that land late are ignored.
  - clickhouse-connect returns naive datetimes. Sent without a zone, a browser in Tokyo reads them as local time, 9 hours off. The API marks them UTC.
  - `max()` over no rows in ClickHouse returns 1970-01-01, not NULL. Use `maxOrNull()`.

## Rules → proposals (`rules/`, package `adops_rules`)

- **Engine** (`engine.py`, pure, no I/O): `evaluate(rules, ad_days, ad_states, window_end)` sums each ad's cost and CV over the rule's window, then compares.
  - Rule (pydantic): `metric` ∈ cpa / cost / cv, `op` ∈ > >= < <=, `threshold`, `window_days` (1–90), `min_cost`, `min_cv`, `action` = `{"type": "pause"}` or `{"type": "set_budget", "change_pct": 20}`, `enabled`, `dry_run`, `auto` (approved by the rule itself: saved PROPOSED then moved to APPROVED with actor `rule`; still goes through the guardrail; never for a dry run). Anything else is rejected; comparisons come from `operator`, never `eval`.
  - CPA rules never act on an ad without conversions. Budget changes are proposed as absolute amounts (10,000 → 12,000).
- **Store** (`store.py`, Postgres, psycopg 3): rules (`spec` jsonb) and actions. A proposal's `idempotency_key` is `rule:platform:ad:window_end` with a UNIQUE constraint, inserted with `ON CONFLICT DO NOTHING`: re-running a day adds nothing. Status `PROPOSED`, or `DRY_RUN` for dry-run rules.
- **Migrations:** numbered SQL files in `adops_rules/migrations/` (package data), applied by `migrate()` and tracked in `schema_migrations`. The compose `migrate` service runs them once (`python -m adops_rules.store`); `api` and `airflow` wait for it to finish (`service_completed_successfully`) and never run DDL themselves. Tests migrate their own throwaway DB.
- **`evaluate_rules`** (DAG task, after `dbt_test`): reads `fct_ad_daily` for the longest window, ad state from fake-ads (`GET /_state/ads?account_id=`: status and daily budget per ad), rules from Postgres, saves proposals. The window ends on the run's day.
- **API:** `POST /api/rules` (422 outside the allow-list), `GET /api/rules`, `PATCH /api/rules/{id}` `{"enabled": false}`, `GET /api/proposals?status=`, `POST /api/proposals/{id}/approve|reject`. **Web:** "Đề xuất" tab with Approve / Reject on PROPOSED rows.

```bash
curl -X POST localhost:8090/api/rules -H 'Content-Type: application/json' -d '{"name": "CPA 7 ngày > 8,000 thì dừng",
  "metric": "cpa", "op": ">", "threshold": 8000, "window_days": 7, "min_cost": 10000, "min_cv": 1, "action": {"type": "pause"}}'
```

- **Known risk:** recent days still miss late conversions, so their CPA looks too high and a CPA rule can pause a good ad (seen here: CPA 274,557 on an ad whose conversions had not arrived). Mitigations: `min_cv`, or end the window a few days back. Not done yet.


## Approve → executor (`adops_rules/executor.py`, compose service `executor`)

```
PROPOSED ──approve──► APPROVED ──claim──► EXECUTING ──guardrail allow/clamp, ok──► DONE
    └─reject──► REJECTED      ▲  ▲              ├─guardrail deny ─────────────────► BLOCKED
                              │  │              ├─4xx (not 429) ──────────────────► FAILED
                              │  └── 5xx/429/connection error, retry_at = +10 s × attempts (3rd time: FAILED)
                              │                 └─timeout after sending ──► UNKNOWN ─┐
                              └──── reconcile: ad not as intended ◄──────────────────┤ (also EXECUTING with
                                    reconcile: ad already as intended ──► DONE ◄─────┘  an expired lease)
                    kill switch on: nothing is claimed, actions wait in APPROVED
```

- **Approve / Reject** only move a PROPOSED action (`UPDATE ... WHERE status = 'PROPOSED'`). Repeating one is a no-op that returns the current row (double click, network retry); approving a REJECTED or DRY_RUN action is 409. Approve stores the request's W3C `traceparent` on the row.
- **Executor:** its own process (not Airflow). `run_once` claims one APPROVED action with `FOR UPDATE SKIP LOCKED` (parallel executors never take the same row), commits EXECUTING with a 30 s lease before calling the platform, sends an absolute change (`{"status": "PAUSED"}` / `{"daily_budget": 12000}`, never a percentage) with the action's `Idempotency-Key`, then marks DONE. Polls every second when idle.
- **One trace across the queue:** the executor starts `execute action` as a child of the stored `traceparent`, so Tempo shows API → Postgres UPDATE → executor → fake-ads call → Postgres in one trace. The trace starts at the API (no browser OTel SDK). The executor's Postgres span is manual: auto-instrumenting psycopg there would add a root trace per idle poll.
- **fake-ads writes:** `POST /_state/ads/{ad_id}` (absolute values only, 422 otherwise), `GET /_state/writes` (every write received, for counting real calls). One shape for both platforms; real Google and Meta differ.

- **Guardrail** (`adops_rules/guardrail.py`, pure): `check(action, live_state, ad_history, account_today, now, config)` → allow / clamp / deny with a reason. Budget changes held within ±20% of the ad's **live** budget (read from fake-ads just before sending); 24 h cooldown per ad; 10 actions per account per JST day. Defaults in `guardrail.Config`. The executor stores `{verdict, reason, requested}` in `actions.guardrail`; a clamped action's `after_value` is what was really sent.
- **Failures (#14):** the executor's caller does not retry by itself (`max_attempts=1`); retries go through the queue so they are visible (`attempts`, `retry_at`, `error`). A timed-out write becomes UNKNOWN instead of being sent again blindly. The value to send (after the guardrail) is written to the row **before** the call, so reconcile knows what was meant.
- **Reconcile:** `reconcile_once` takes one UNKNOWN action, or an EXECUTING one whose 30 s lease ran out (its executor died), reads the ad on fake-ads: already as intended → DONE without writing again; otherwise → APPROVED to run again. The executor loop runs `reconcile_once` then `run_once`.
- **fake-ads write faults:** `PUT /_fake/write-faults {"status": 500}` answers writes with that error without writing; `{"delay": 15}` writes, then answers 15 s later (longer than the executor's 10 s timeout); `{}` clears.
- **Metric:** `adops_action_latency_seconds{status}` histogram, approval to DONE / FAILED / BLOCKED. Grafana → Explore → Prometheus: `histogram_quantile(0.95, sum by (le, status) (rate(adops_action_latency_seconds_bucket[15m])))`. Exported every 60 s, so points of a killed executor not yet exported are lost.
- **Audit (#15):** table `audit`, one row per status change of an action: when, who (`actor`), from → to, before / after value, detail (error or guardrail reason). Written by a Postgres trigger on `actions`, so every path that moves an action is recorded, including a manual `psql` UPDATE. Whoever starts a turn sets `actions.actor` in the same UPDATE (`rule:<id>` on insert, `rule` for auto-approve, `operator` for Approve/Reject — no login in this demo, `executor:<worker>` on claim, `reconcile`); later updates in that turn inherit it. Append-only in the database: UPDATE, DELETE and TRUNCATE on `audit` raise an error. `GET /api/audit?action_id=` is the only route (other methods → 405); "Audit" tab in the web UI. Actions created before migration 005 have no audit history.
- **Kill switch:** `system_flags` row in Postgres, `GET/PUT /api/kill-switch {"on": true}`, button on the "Đề xuất" tab. Checked inside the claim statement: while on, nothing is claimed and approved actions wait (not BLOCKED); turning it off resumes them.


## Re-parse from raw (#16)

`make reparse START=2026-12-21 END=2026-12-27 [ACCOUNT=act_7778889999]` re-normalizes the newest raw object of every (account, day) in the range, upserts it into ClickHouse, then runs `dbt run`. Use it after fixing a bug in an adapter's `normalize`: numbers are corrected from the stored API responses, without calling the platform again.

- **No API call by construction:** the CLI (`python -m adops_ingest.reparse`, run inside the airflow container) builds adapters with no HTTP client (`http=None`); only `normalize` is used.
- **Newest raw wins:** `RawStore.latest` takes the largest key under `platform/acc=/date=/`; run names start with a UTC timestamp to the microsecond, so that is the latest fetch (the one with the most late conversions).
- **No duplicates:** the reload is a newer version of the same rows (`ReplacingMergeTree(loaded_at)`, read with `FINAL`; `fct_ad_daily` keeps the latest `loaded_at`).
- **Missing partitions are reported:** a WARNING log per partition, a `MISSING raw: …` line each at the end, and exit code 1 (the rest is still loaded and dbt still runs).
- **One trace per run:** span `reparse range` → `reparse` per partition → S3 list / get, ClickHouse insert (service `adops-reparse`).


## Observability: Grafana dashboard, logs in Loki (#17)

- **Dashboard "Ad Ops Lab"** (http://localhost:3000/d/adops-lab), provisioned at start from `grafana/` (mounted into the lgtm image), no clicking:
  - **Độ tươi dữ liệu:** `adops_data_age_seconds` = now − newest `loaded_at` in `fct_ad_daily`, from the API (a gauge read every 60 s; the lgtm Grafana has no ClickHouse plugin). Normal: under ~25 h (DAG at 00:00 JST). Pause the DAG and it only grows.
  - **Lỗi API nền tảng:** `ads_api_errors_total{status}`, 429 / 5xx / transport responses the resilient caller met.
  - **Độ trễ executor:** p50 / p95 of `adops_action_latency_seconds` (approval → DONE / FAILED / BLOCKED), plus actions finished per status.
- **Logs → Loki over OTLP:** `setup_telemetry` adds an OTLP log exporter next to traces and metrics, so every service's logs reach Loki with `trace_id` / `span_id`. JSON lines still go to stdout (`docker compose logs`).
- **Tempo → Loki:** in a trace, open a span and click **Related logs**: Grafana opens Loki with `{service_name="…"} | trace_id = "…"` (the lgtm Tempo datasource is already set up for it). The executor logs `action executed` / `action reconciled` inside the action's span for this.
- **fake-ads keeps its state:** ad changes and the write log are saved to `/data/state.json` (volume `fake-ads-data`, `STATE_FILE`), so rebuilding fake-ads no longer turns paused ads back to ACTIVE. `make reset` wipes it with the other volumes.

## Notes

- SeaweedFS replaces MinIO (the original plan): MinIO stopped publishing images in 2025. It speaks the same S3 API, so the boto3 code does not change.
- Seed size: 3 accounts, 48 ads; fake-ads generates any date on demand.
