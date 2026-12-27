.PHONY: up down reset smoke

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
