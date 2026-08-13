from pathlib import Path

from algorithm_api.main import app as algorithm_app
from capability_worker.main import app as worker_app
from control_api.main import app as control_app
from runtime_api.main import app as runtime_app

ROOT = Path(__file__).resolve().parents[3]


def _assert_no_foundation_501(document: dict[str, object]) -> None:
    paths = document["paths"]
    assert isinstance(paths, dict)
    for path, operations in paths.items():
        assert isinstance(operations, dict)
        for operation in operations.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            assert "501" not in operation["responses"], path


def test_public_openapi_contains_only_v5_product_routes() -> None:
    exempt_platform_paths = {"/api/v2/auth/local-token", "/api/v2/auth/logout"}
    paths = control_app.openapi()["paths"]
    product_paths = [
        path
        for path in paths
        if path.startswith("/api/") and path not in exempt_platform_paths
    ]
    assert product_paths
    assert all(path.startswith("/api/v5/") for path in product_paths)


def test_internal_openapi_contains_no_legacy_or_placeholder_routes() -> None:
    for app in (algorithm_app, runtime_app, worker_app):
        document = app.openapi()
        assert not [
            path
            for path in document["paths"]
            if path.startswith(("/internal/v2/", "/internal/v4/"))
        ]
        _assert_no_foundation_501(document)
    _assert_no_foundation_501(control_app.openapi())


def test_legacy_maintenance_jobs_and_scripts_are_absent() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    operations = (ROOT / "docs/operations.md").read_text(encoding="utf-8")
    for value in (
        "v4-data-reset",
        "provider-execution-upgrade",
        "reset_hybrid_v4_data",
        "upgrade_provider_execution",
    ):
        assert value not in compose
        assert value not in makefile
        assert value not in operations
    assert not (ROOT / "backend/scripts/reset_hybrid_v4_data.py").exists()
    assert not (ROOT / "backend/scripts/upgrade_provider_execution.py").exists()
