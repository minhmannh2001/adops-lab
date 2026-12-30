# Ad Ops Lab

A small, fully local **ad operations platform**, built to learn how ad-tech back ends work. It pulls daily ad stats from fake Google Ads and Meta APIs, stores them in a data warehouse, shows cost per conversion (CPA) on a dashboard, and runs rules that pause ads or change budgets, with approvals, safety limits and an audit log. Every step is traced with OpenTelemetry, so you can follow one click from the browser to the ad platform.

No cloud account and no real ad account are needed: everything runs in Docker on one machine.

![CPA dashboard: totals, cost per day, CPA per day and a table per campaign](docs/images/web-dashboard.jpg)

**What you can learn here**

- The ad-ops problems behind the code: rate-limited and flaky platform APIs, two platforms with different units, numbers of past days that keep changing (late conversions), and automation that must never spend a customer's money twice.
- The usual tools: Airflow, ClickHouse, dbt, S3, Postgres, FastAPI, React, OpenTelemetry with Grafana (Tempo, Loki, Prometheus).
- Patterns: idempotent loads, retries with backoff and token buckets, a job queue on Postgres (`SKIP LOCKED`), leases, reconcile after timeouts, guardrails, one trace across a queue.

## Ad ops in two minutes

An advertiser (say, a cosmetics shop) buys ads on Google and Meta. Each **account** holds **campaigns**, each campaign holds **ads**. Every day each ad has:

- **cost**: money spent (yen here);
- **conversions (CV)**: purchases the ad brought;
- **CPA** = cost / CV: what one purchase cost. No conversions means CPA is *undefined*, not 0.

| Ad | Cost | CV | CPA |
|---|---|---|---|
| G1 | 60,000 | 4 | 15,000 |
| G2 | 20,000 | 10 | 2,000 |
| M1 | 12,000 | 0 | — |

With a target CPA of 8,000 yen, an operator would pause G1 and give G2 more budget. This project automates that loop, and handles what makes it hard:

- **Late conversions:** a purchase made today can be credited to an ad click from days ago. Meta keeps updating a day for 28 days, Google for 14. So yesterday's CPA looks worse than it really is, and every daily run must refetch recent days without creating duplicate rows.
- **Platform APIs** limit calls per second and fail now and then.
- **Automation is dangerous:** a rule that runs twice, or on bad data, burns real money. So actions need approval, limits (at most ±20% budget change, one change per ad per 24 h) and a record of who did what.

## Architecture

```
            fake Google / Meta APIs (fake-ads)
                 ▲ read stats        ▲ pause ad / set budget
                 │                   │
  Airflow DAG (daily, 00:00 JST)     │
   fetch ─► raw JSON in S3           │
   load  ─► ClickHouse               │
   dbt   ─► fact + mart tables       │
   rules ─► proposals ──► Postgres ──┤
                            ▲        │
          Web UI ─► API ────┘   executor (queue worker):
          (approve)              guardrail ─► call platform ─► audit

  every service ──OTLP──► Grafana LGTM: traces (Tempo), logs (Loki), metrics (Prometheus)
```

| Part | Tool | Folder |
|---|---|---|
| Fake ad platforms (deterministic data, injectable faults) | FastAPI | `fake-ads/` |
| Ingest: fetch, raw storage, load | Python, httpx, boto3 | `ingest/` |
| Raw storage (every API response kept) | SeaweedFS (S3 API) | — |
| Warehouse | ClickHouse | — |
| Transformations and data tests | dbt | `dbt/` |
| Scheduling, backfills | Airflow 3 | `airflow/` |
| Rules, guardrail, executor, audit | Python, Postgres | `rules/` |
| Dashboard API | FastAPI | `api/` |
| Web UI (labels in Vietnamese) | React, Vite, Recharts | `web/` |
| Traces, logs, metrics | OpenTelemetry, `grafana/otel-lgtm` | `grafana/` |

## Quick start

**Requirements:** Docker with at least 8 GB of memory for its VM (the stack uses about 5 GB), `make`, `curl`. Built on Apple M4 (arm64); amd64 should work too. For `make test`: [uv](https://docs.astral.sh/uv/).

### 1. Start everything

```bash
git clone https://github.com/minhmannh2001/adops-lab.git
cd adops-lab
make up       # build and start all services, wait until healthy (first time: several minutes)
make smoke    # check every service answers
```

| Service | URL | Login (local dev only) |
|---|---|---|
| Web dashboard | http://localhost:5173 | none |
| Airflow | http://localhost:8081 | none |
| Grafana (traces, logs, metrics) | http://localhost:3000, dashboard `/d/adops-lab` | admin / admin |
| API docs | http://localhost:8090/docs | none |
| fake-ads API docs | http://localhost:8080/docs | none |
| S3 file browser | http://localhost:8888/buckets/ | none |
| ClickHouse HTTP | http://localhost:8123 | adops / adops |
| Postgres | localhost:5432, db `adops` | adops / adops |

The passwords are fixed dummy values for this local stack. Do not expose these ports.

`make down` stops everything; `make reset` wipes all data and starts again.

### 2. Load data

The DAG `adops_daily` starts paused. Unpausing it makes Airflow run every day from its `start_date` (2026-12-20) until today, two days at a time:

```bash
AF="docker compose exec airflow airflow"
$AF dags unpause adops_daily
```

Watch the runs in the Airflow UI. Each run fetches all 3 accounts, keeps the raw responses in S3, loads ClickHouse, rebuilds the dbt models and runs the data tests. A run takes about 1–3 minutes, because it refetches the last 28 days of Meta and 14 days of Google for late conversions.

![Airflow: one row per task, one column per daily run; the red square is a run that failed and was fixed](docs/images/airflow.jpg)

> Running this long after December 2026? Every missed day becomes one run. Change `start_date` in `airflow/dags/adops_daily.py` to a recent date before unpausing (the DAG folder is mounted; no rebuild).

Then open the **web dashboard** (http://localhost:5173): pick an account and a date range to see cost, conversions and CPA per ad, campaign or day.
The screenshot at the top of this page is that view.

### 3. Add rules, approve an action

Rules are JSON, checked against an allow-list (no code is ever evaluated):

```bash
# Pause ads whose 7-day CPA is over 8,000 yen
curl -X POST localhost:8090/api/rules -H 'Content-Type: application/json' -d '{"name": "CPA 7 ngày > 8,000 thì dừng",
  "metric": "cpa", "op": ">", "threshold": 8000, "window_days": 7, "min_cost": 10000, "min_cv": 1, "action": {"type": "pause"}}'

# Ask +50% budget for ads with CPA under 3,000 (the guardrail will cut it to +20%)
curl -X POST localhost:8090/api/rules -H 'Content-Type: application/json' -d '{"name": "CPA < 3,000 thì tăng ngân sách 50%",
  "metric": "cpa", "op": "<", "threshold": 3000, "window_days": 7, "min_cost": 1000, "min_cv": 1,
  "action": {"type": "set_budget", "change_pct": 50}}'

$AF dags trigger adops_daily      # rules run at the end of each DAG run
```

After the run, the web UI's **"Đề xuất"** (proposals) tab lists what the rules propose. Click **Approve** on one: the executor picks it up within a second, checks the guardrail, calls the fake platform, and the row becomes DONE (or BLOCKED, with the reason). The **"Audit"** tab shows each step: who, when, from which status to which.

![Proposals: what each rule proposes, its reason, and the guardrail's verdict (here: blocked by the 24 h cooldown)](docs/images/web-proposals.jpg)

The audit of one action whose platform call timed out: the executor marked it UNKNOWN, then `reconcile` read the ad back, found it already paused and closed it as DONE without sending the change twice.

![Audit trail of one action: rule, operator, executor, reconcile](docs/images/web-audit.jpg)

### 4. Follow it in Grafana

Grafana → Explore → Tempo → Search, service `adops-api` → open the newest `POST /api/proposals/{action_id}/approve` trace. You see the API request, the Postgres update, then (after the queue) the executor reading the ad and calling fake-ads, all in one trace. Open the `execute action` span and click **Related logs** to see the executor's log lines for exactly that action.

![One trace: the approve request in the API (blue), then the executor reading the ad, updating Postgres and calling fake-ads (green)](docs/images/tempo-trace.jpg)

![Related logs: Grafana opens Loki next to the trace, filtered by the span's trace_id](docs/images/tempo-to-loki.jpg)

The **Ad Ops Lab** dashboard (http://localhost:3000/d/adops-lab) shows data freshness, platform API errors and executor latency.

![Grafana dashboard: data freshness, platform API errors during a FAIL_RATE=0.3 run, executor latency p50/p95, actions finished per status](docs/images/grafana-dashboard.jpg)

## Scenarios to try

Each scenario: **do** (commands), **look** (where), **expect** (result). Start with `make up`. Shortcuts used below:

```bash
AF="docker compose exec airflow airflow"
$AF dags unpause adops_daily      # paused DAGs run nothing, manual triggers included
```

Runs take 1–3 minutes; watch them in the Airflow UI (http://localhost:8081, DAG `adops_daily`).

### 1. Platform API fails 30% of calls

- **Do:**
  ```bash
  FAIL_RATE=0.3 docker compose up -d --wait fake-ads
  $AF dags trigger adops_daily -c '{"account_id": "1112223333", "lookback_days": 3}'
  # when the run is done, back to normal:
  docker compose up -d --wait fake-ads
  ```
- **Look:** Grafana dashboard, panel "Lỗi API nền tảng"; Airflow run; Tempo (Explore → Tempo → Search, service `adops-airflow`) → a `fetch` trace.
- **Expect:** bars of HTTP 500 on the panel; the run still succeeds (each call is retried with backoff); in the trace, a `POST` span with `http.status_code` 500 (red) before the one with 200. The same rows in the dashboard as without faults.

### 2. Backfill 7 days

- **Do:**
  ```bash
  $AF backfill create --dag-id adops_daily --from-date 2026-12-01 --to-date 2026-12-07 \
      --max-active-runs 2 --reprocess-behavior completed \
      --dag-run-conf '{"account_id": "act_7778889999", "lookback_days": 0}'
  ```
  Without `--reprocess-behavior completed`, days that already have a successful run are skipped (default `none`: only missing runs).
- **Look:** Airflow UI, DAG runs; the web dashboard (http://localhost:5173), account `act_7778889999`, range 1–7/12, grouped by day.
- **Expect:** 7 runs (1..7/12 JST), never more than 2 running at once; one fetch task per run; 7 days of data in the dashboard. Run it again: no duplicate rows (same totals).

### 3. Onboard a new account

The account lists are code in this demo (no accounts table yet), in two places.

- **Do:**
  1. `fake-ads/generator.py`, `_ACCOUNTS`: add `("meta", "act_1231231234", 2, 3),` (platform, id, campaigns, ads per campaign).
  2. `ingest/adops_ingest/planner.py`, `ACCOUNTS`: add `"act_1231231234": "meta",`.
  3. Rebuild and backfill only that account:
     ```bash
     docker compose up -d --build --wait fake-ads airflow
     $AF dags unpause adops_daily
     $AF backfill create --dag-id adops_daily --from-date 2026-12-20 --to-date 2026-12-26 \
         --max-active-runs 2 --reprocess-behavior completed \
         --dag-run-conf '{"account_id": "act_1231231234", "lookback_days": 0}'
     ```
     These days already have scheduled runs (catchup), so `--reprocess-behavior completed` is required: without it the backfill finishes at once with no run, although it logs "Created backfill Dag run". The re-run days take this conf (only the new account).
- **Look:** web dashboard, account picker; the S3 browser (http://localhost:8888/buckets/raw/): only `meta/acc=act_1231231234/` gets new objects.
- **Expect:** `act_1231231234` in the picker, 6 ads, 20–26/12 filled; the other accounts were not called.
- **Undo** (all three steps: with the account still in ClickHouse, `evaluate_rules` asks fake-ads for its ads, gets 404 and fails):
  ```bash
  git checkout fake-ads/generator.py ingest/adops_ingest/planner.py
  docker compose up -d --build --wait fake-ads airflow
  docker compose exec clickhouse clickhouse-client -u adops --password adops \
      -q "DELETE FROM adops.ad_stats_daily WHERE account_id = 'act_1231231234'"
  docker compose exec airflow sh -c 'cd /opt/adops/dbt && /home/airflow/dbt-venv/bin/dbt run -q --profiles-dir . --target-path /tmp/dbt-target --log-path /tmp/dbt-logs'
  ```
  Its raw objects stay in S3 (harmless) until `make reset`.

### 4. Late conversion

Meta reports a day's conversions over 28 days, Google over 14. fake-ads has a movable "today".

- **Do:**
  ```bash
  curl -X PUT localhost:8080/_fake/today -H 'Content-Type: application/json' -d '{"date": "2026-12-28"}'
  $AF dags trigger adops_daily -c '{"account_id": "1112223333"}'
  # after the run, note the CPA of 24/12 (below), then move "today" one day:
  curl -X PUT localhost:8080/_fake/today -H 'Content-Type: application/json' -d '{"date": "2026-12-29"}'
  $AF dags trigger adops_daily -c '{"account_id": "1112223333"}'
  curl -s 'localhost:8090/api/accounts/1112223333/cpa?start=2026-12-24&end=2026-12-24&group_by=day'
  # finally back to the real date:
  curl -X PUT localhost:8080/_fake/today -H 'Content-Type: application/json' -d '{"date": null}'
  ```
- **Look:** the API response, or the web dashboard (account `1112223333`, day 24/12).
- **Expect:** after the second run, 24/12 has more CV and a lower CPA than after the first: the daily run refetches the last 14 days (lookback) and the newer numbers replace the old ones, still one row per ad and day.

### 5. Approve twice

- **Do:** web dashboard → tab "Đề xuất" → filter PROPOSED → double-click **Approve** on one row (or run `curl -X POST localhost:8090/api/proposals/<id>/approve` twice). No PROPOSED rows? Trigger a run (scenario 4's trigger) so the rules propose.
- **Look:** tab "Audit" (filter by that id); `curl -s localhost:8080/_state/writes` (every write fake-ads received).
- **Expect:** the action ends DONE (or BLOCKED by the guardrail, see 6) with one APPROVED in its audit and at most one write for that ad. Reject another row, then Approve it: HTTP 409.

### 6. Budget clamp (guardrail)

- **Do:** a rule that asks +50% budget (skip the `curl` if you added it in Quick start), then approve what it proposes:
  ```bash
  curl -X POST localhost:8090/api/rules -H 'Content-Type: application/json' -d '{"name": "CPA < 3,000 thì tăng ngân sách 50%",
    "metric": "cpa", "op": "<", "threshold": 3000, "window_days": 7, "min_cost": 1000, "min_cv": 1,
    "action": {"type": "set_budget", "change_pct": 50}}'
  $AF dags trigger adops_daily -c '{"account_id": "4445556666"}'
  ```
  After the run, Approve one of its `set_budget` proposals in "Đề xuất".
- **Look:** "Đề xuất" (columns guardrail / value), "Audit".
- **Expect:** the budget sent is held within ±20% of the ad's live budget. Example: live 39,000, asked 58,500, sent 46,800: the value column shows "46,800 (clamp từ 58,500)", the guardrail column "budget 58,500 is beyond ±20% of current 39,000: sent 46,800". An ad changed in the last 24 h is BLOCKED (cooldown) instead; an account's 11th action in one JST day is BLOCKED too.

### 7. Kill switch

- **Do:** "Đề xuất" → **Kill switch** on (or `curl -X PUT localhost:8090/api/kill-switch -H 'Content-Type: application/json' -d '{"on": true}'`), Approve one proposal, wait 10 s, switch off.
- **Look:** "Đề xuất" (status), `curl -s localhost:8080/_state/writes`.
- **Expect:** while on, the action stays APPROVED and nothing is written; a few seconds after switching off it runs (DONE / BLOCKED).

### 8. Timeout, then reconcile

- **Do:**
  ```bash
  curl -X PUT localhost:8080/_fake/write-faults -H 'Content-Type: application/json' -d '{"delay": 15}'
  # Approve one proposal in the UI, wait 20 s, then clear the fault:
  curl -X PUT localhost:8080/_fake/write-faults -H 'Content-Type: application/json' -d '{}'
  ```
- **Look:** "Audit" for that action; `docker compose logs executor --since 1m`.
- **Expect:** EXECUTING → UNKNOWN (the executor waited 10 s; fake-ads did write, but answered late) → DONE by `reconcile`, which read the ad back and found it already as intended. One write in `/_state/writes`, not two.

### 9. Follow one trace from the UI to fake-ads

- **Do:** Approve one proposal in the UI.
- **Look:** Grafana → Explore → Tempo → Search, service `adops-api`, name `POST /api/proposals/{action_id}/approve` → newest trace. Open the `execute action` span → **Related logs**.
- **Expect:** one trace: API request → Postgres UPDATE → (queue) → `adops-executor` `execute action` → `GET` live ad → Postgres → `POST` to fake-ads → Postgres. The logs pane shows that span's executor log lines (`HTTP Request: GET …`, `POST …`, `action executed`).

### 10. Data gets stale

- **Do:** `$AF dags pause adops_daily`, wait a few minutes (or a day).
- **Look:** dashboard panel "Độ tươi dữ liệu".
- **Expect:** the number only grows (+60 s per minute). Unpause: the next run brings it back near 0.


## Repository layout

```
fake-ads/   fake Google Ads / Meta APIs: data generator, faults, ad state and writes
ingest/     adapters per platform, resilient HTTP caller, raw store, ClickHouse loader, re-parse CLI,
            shared telemetry setup (adops_ingest.telemetry)
dbt/        staging → fct_ad_daily → mart_cpa_daily, unit and data tests
airflow/    the daily DAG and its image
rules/      rule engine, Postgres store and migrations, guardrail, executor, reconcile, audit
api/        FastAPI: CPA, rules, proposals, approve/reject, audit, kill switch, data-age metric
web/        React dashboard, proposals and audit pages (nginx in compose)
grafana/    provisioned Grafana dashboard
scripts/    smoke test, Postgres init
docs/       PRD, decisions, issues (Vietnamese) and the component reference (English)
```

## Tests

```bash
make up      # integration tests use the running ClickHouse, Postgres and S3 (throwaway databases/buckets)
make test    # fake-ads, ingest, rules and api suites, then dbt unit tests
```

Unit tests cover the logic-heavy modules (generator, adapters, retry and token bucket, rule engine, guardrail); integration tests cover loads, the executor and the API against real containers. The web UI and the DAG are thin layers, checked by running the scenarios above.

## Documentation

- [docs/reference.md](docs/reference.md): how each component works, its options and the gotchas found while building it.
- [docs/prd.md](docs/prd.md): product requirements: problem, user stories, modules, testing decisions (Vietnamese).
- [docs/decisions.md](docs/decisions.md): decisions and milestones (Vietnamese).
- [docs/issues/](docs/issues/): the 17 build steps, each with acceptance criteria and a "Kết quả" (results) section of what was built and checked (Vietnamese).

## Known limitations

This is a learning project, not production software.

- No login: every approval is recorded as `operator`. One Postgres user for everything.
- Accounts are listed in code (`fake-ads/generator.py`, `ingest/adops_ingest/planner.py`), not in a table.
- Recent days miss late conversions, so their CPA looks too high and a CPA rule can pause a good ad. `min_cv` helps; ending the rule window a few days back would help more.
- The DAG has a fixed `start_date` with catchup on (see Quick start).
- Metrics not yet exported when a process is killed are lost; the per-account rate limit is per process.
