.PHONY: up down reset smoke test reparse

up:
	docker compose up -d --wait
	docker compose run --rm s3-init

down:
	docker compose down

reset:
	docker compose down -v
	$(MAKE) up

reparse:  # make reparse START=2026-12-21 END=2026-12-27 [ACCOUNT=act_7778889999]: raw (S3) -> ClickHouse -> dbt, no API call
	docker compose exec airflow sh -c 'python -m adops_ingest.reparse $(START) $(END) $(if $(ACCOUNT),--account $(ACCOUNT)); rc=$$?; \
	  cd /opt/adops/dbt && /home/airflow/dbt-venv/bin/dbt run -q --profiles-dir . --target-path /tmp/dbt-target --log-path /tmp/dbt-logs; \
	  exit $$rc'

smoke:
	./scripts/smoke.sh

test:  # integration tests need `make up`
	cd fake-ads && uv run pytest -q
	cd ingest && uv run pytest -q
	cd rules && uv run pytest -q
	cd api && uv run pytest -q
	cd dbt && uv run dbt run --profiles-dir . --target ci --empty -q && uv run dbt test --profiles-dir . --target ci --select test_type:unit
