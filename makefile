.PHONY: dev test lint migrate-up migrate-down logs restart seed

dev:
	docker compose up

test:
	docker compose exec asr_app pytest

lint:
	docker compose exec asr_app python -m flake8 app/ tests/ --max-line-length=120

migrate-up:
	docker compose exec asr_app alembic upgrade head

migrate-down:
	docker compose exec asr_app alembic downgrade -1

logs:
	docker compose logs -f

restart:
	docker compose restart asr_app

seed:
	docker compose exec asr_app python -m app.db.seed
