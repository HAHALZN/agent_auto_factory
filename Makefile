.PHONY: bootstrap check test integration contracts seed compose-up compose-down compose-destroy-volumes compose-diagnose web-check v5-data-reset v5-smoke v5-e2e v5-foundation-write v5-foundation-check

bootstrap:
	uv sync --all-packages --all-extras
	cd frontend/console && npm ci

check:
	uv lock --check
	uv run ruff check contracts backend algorithm tests
	uv run mypy
	uv run python -m backend.scripts.export_contracts --check
	uv run python -m backend.scripts.freeze_v5_foundation --check
	uv run pytest -m "not integration and not e2e"
	uv run pytest backend/tests/seams -q
	$(MAKE) web-check

test:
	uv run pytest

integration:
	uv run pytest -m integration

contracts:
	uv run python -m backend.scripts.export_contracts
	cd frontend/console && npm run generate:api

seed:
	docker compose run --rm seed

v5-data-reset:
	uv run python -m backend.scripts.v5_data_reset --execute

v5-smoke:
	docker compose exec control-api python -m backend.scripts.v5_smoke

v5-e2e:
	uv run pytest backend/tests/e2e/test_v5_human_first.py -m e2e -q
	cd frontend/console && npm run test:e2e -- --config playwright.real.config.ts tests/e2e/v5-human-first-real.spec.ts

v5-foundation-write:
	test -n "$(FOUNDATION_COMMIT)"
	uv run python -m backend.scripts.freeze_v5_foundation --write --foundation-commit "$(FOUNDATION_COMMIT)"

v5-foundation-check:
	uv run python -m backend.scripts.freeze_v5_foundation --check

compose-up:
	BUILD_REVISION=$$(git rev-parse --short=12 HEAD) docker compose build
	$(MAKE) seed
	docker compose up -d --wait

compose-down:
	docker compose down

compose-destroy-volumes:
	docker compose down -v

compose-diagnose:
	docker compose exec control-api sh -c 'printf "image_revision=%s\n" "$$BUILD_REVISION"'
	docker compose exec algorithm-api python -c 'from agent_contracts import WorkflowRevision; assert WorkflowRevision.model_fields; print("contracts=v5-ok")'
	docker compose exec postgres psql -U $${POSTGRES_USER:-agent_factory_migrator} -d $${POSTGRES_DB:-agent_factory} -Atc 'select version_num from alembic_version'
	docker compose exec postgres psql -U $${POSTGRES_USER:-agent_factory_migrator} -d $${ALGORITHM_DB:-agent_factory_algorithm} -Atc 'select version_num from alembic_version'

web-check:
	cd frontend/console && npm run typecheck && npm run test && npm run build
