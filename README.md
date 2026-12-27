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
- **Tests:** `cd fake-ads && uv run pytest`

## Notes

- The PRD says MinIO. MinIO stopped publishing images in 2025, so SeaweedFS is used instead. It speaks the same S3 API, so code using boto3 does not change.

## Seed size (decided)

3 accounts, about 50 ads, 60 days.
