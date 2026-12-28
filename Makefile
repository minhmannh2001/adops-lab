.PHONY: up down reset smoke test

up:
	docker compose up -d --wait
	docker compose run --rm s3-init

down:
	docker compose down

reset:
	docker compose down -v
	$(MAKE) up

smoke:
	./scripts/smoke.sh

test:  # integration tests need `make up`
	cd fake-ads && uv run pytest -q
	cd ingest && uv run pytest -q
	cd rules && uv run pytest -q
	cd api && uv run pytest -q
	cd dbt && uv run dbt run --profiles-dir . --target ci --empty -q && uv run dbt test --profiles-dir . --target ci --select test_type:unit
