.PHONY: bootstrap check test integration contracts seed compose-up compose-down web-check

bootstrap:
	uv sync --all-packages --all-extras
	cd web && npm ci

check:
	uv run ruff check packages services builtin_capabilities scripts tests migrations
	uv run mypy packages services builtin_capabilities scripts
	uv run python -m scripts.export_contracts --check
	uv run pytest -m "not integration and not e2e"
	$(MAKE) web-check

test:
	uv run pytest

integration:
	uv run pytest -m integration

contracts:
	uv run python -m scripts.export_contracts
	cd web && npm run generate:api

seed:
	docker compose run --rm seed

compose-up:
	docker compose up --build

compose-down:
	docker compose down

web-check:
	cd web && npm run typecheck && npm run test && npm run build
