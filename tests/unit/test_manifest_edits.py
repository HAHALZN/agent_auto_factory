from builder_api.service import _graph_patch_errors


def test_graph_patch_accepts_constrained_node_and_edge_changes() -> None:
    assert (
        _graph_patch_errors(
            [
                {
                    "op": "replace",
                    "path": "/nodes/2/timeout_seconds",
                    "value": 45,
                },
                {
                    "op": "replace",
                    "path": "/nodes/2/retry/max_attempts",
                    "value": 2,
                },
                {
                    "op": "add",
                    "path": "/edges/-",
                    "value": {"source": "extract", "target": "score"},
                },
            ]
        )
        == []
    )


def test_graph_patch_rejects_solution_identity_and_arbitrary_json_patch_ops() -> None:
    errors = _graph_patch_errors(
        [
            {"op": "replace", "path": "/version", "value": "9.9.9"},
            {"op": "copy", "path": "/nodes/0", "from": "/nodes/1"},
            {"op": "replace", "path": "/nodes/0", "value": {}},
        ]
    )
    assert len(errors) == 3
    assert "outside the constrained DAG surface" in errors[0]
    assert "unsupported op" in errors[1]
    assert "cannot replace a complete node" in errors[2]
