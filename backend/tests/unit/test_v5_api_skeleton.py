from algorithm_api.main import app as algorithm_app
from capability_worker.main import app as worker_app
from control_api.main import app as control_app
from runtime_api.main import app as runtime_app


def test_all_services_publish_v5_skeleton_paths() -> None:
    assert "/api/v5/workflow-releases/{release_id}/runs" in control_app.openapi()["paths"]
    assert "/internal/v5/workflow-releases/{release_id}/runs" in runtime_app.openapi()["paths"]
    assert "/internal/v5/workflows/{workflow_id}/patches" in algorithm_app.openapi()["paths"]
    assert "/internal/v5/invocations" in worker_app.openapi()["paths"]
    assert "/internal/v5/runs/{run_id}/debugger" in runtime_app.openapi()["paths"]
    assert (
        "/api/v5/capabilities/{resource_id}/versions/{version}"
        in control_app.openapi()["paths"]
    )
    assert (
        "/api/v5/providers/{resource_id}/versions/{version}/transitions"
        in control_app.openapi()["paths"]
    )
    assert (
        "/api/v5/reference-datasets/{dataset_id}/versions/{version}/export"
        in control_app.openapi()["paths"]
    )


def test_implemented_gap_registry_is_no_longer_a_foundation_stub() -> None:
    operation = control_app.openapi()["paths"]["/api/v5/capability-gaps"]["get"]
    assert "200" in operation["responses"]
    assert "501" not in operation["responses"]


def test_v5_openapi_declares_typed_errors_and_closed_runtime_input() -> None:
    control = control_app.openapi()
    operation = control["paths"]["/api/v5/workflow-releases/{release_id}/runs"]["post"]
    assert "202" in operation["responses"]
    assert "501" not in operation["responses"]
    schemas = control["components"]["schemas"]
    assert "V5ErrorResponse" in schemas
    run_schema = schemas["CreateWorkflowRunV5Request"]
    assert "snapshot" in run_schema["properties"]
    assert "catalog" not in run_schema["properties"]
