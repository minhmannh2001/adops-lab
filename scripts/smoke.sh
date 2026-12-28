#!/usr/bin/env bash
# Checks that every infra service answers. Exit 1 on the first failure.
set -euo pipefail

check() { # name, command...
  local name=$1; shift
  for _ in $(seq 1 30); do
    if "$@" >/dev/null 2>&1; then echo "ok   $name"; return 0; fi
    sleep 2
  done
  echo "FAIL $name"; exit 1
}

check postgres     docker compose exec -T postgres pg_isready -U adops -d adops
check clickhouse   sh -c 'curl -fsS -u adops:adops "http://localhost:8123/?query=SELECT%201" | grep -qx 1'
check s3-api       curl -fsS -o /dev/null http://localhost:8333/raw
check s3-bucket    sh -c 'curl -fsS http://localhost:8888/buckets/ | grep -q raw'
check grafana      sh -c 'curl -fsS http://localhost:3000/api/health | grep -q ok'
check otlp-http    sh -c 'curl -sS -o /dev/null -w "%{http_code}" -X POST -H "Content-Type: application/json" -d "{}" http://localhost:4318/v1/traces | grep -q 200'
check fake-ads     sh -c 'curl -fsS -X POST http://localhost:8080/v18/customers/1112223333/googleAds:search -H "Content-Type: application/json" -d "{\"query\": \"WHERE segments.date BETWEEN '"'"'2026-12-01'"'"' AND '"'"'2026-12-01'"'"'\", \"pageSize\": 1}" | grep -q costMicros'
check airflow      sh -c 'curl -fsS http://localhost:8081/api/v2/monitor/health | grep -q healthy'
check api          sh -c 'curl -fsS http://localhost:8090/api/accounts | grep -q account_id'
check web          sh -c 'curl -fsS http://localhost:5173/ | grep -q "Ad Ops Lab"'
echo "all services up"
