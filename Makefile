.PHONY: bootstrap check test integration contracts seed compose-up compose-down compose-destroy-volumes compose-diagnose web-check

bootstrap:
	uv sync --all-packages --all-extras
	cd frontend/console && npm ci

check:
	uv run ruff check contracts backend algorithm tests
	uv run mypy
	uv run python -m backend.scripts.export_contracts --check
	uv run pytest -m "not integration and not e2e"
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
	docker compose exec algorithm-api python -c 'from agent_contracts import AgentSessionView; assert "graph_candidate" in AgentSessionView.model_fields; from algorithm_api.main import _attach_initial_graph_candidate; print("contracts=ok")'
	docker compose exec postgres psql -U $${POSTGRES_USER:-agent_factory_migrator} -d $${POSTGRES_DB:-agent_factory} -Atc 'select version_num from alembic_version'
	docker compose exec postgres psql -U $${POSTGRES_USER:-agent_factory_migrator} -d $${ALGORITHM_DB:-agent_factory_algorithm} -Atc 'select version_num from alembic_version'

web-check:
	cd frontend/console && npm run typecheck && npm run test && npm run build
