from backend.scripts.v5_demo import (
    DEMO_GATE_ID,
    demo_release_package,
    demo_workflow_revision,
)


def test_demo_seed_is_deterministic_and_all_human() -> None:
    first_revision = demo_workflow_revision()
    second_revision = demo_workflow_revision()
    first_package = demo_release_package()
    second_package = demo_release_package()

    assert second_revision.id == first_revision.id
    assert second_revision.content_hash == first_revision.content_hash
    assert second_package.release.id == first_package.release.id
    assert second_package.release.manifest_hash == first_package.release.manifest_hash
    assert second_package.snapshot.content_sha256 == first_package.snapshot.content_sha256
    assert first_package.release.manifest["execution_coverage"] == "HUMAN_ONLY"
    assert len(first_package.snapshot.action_plans) == 3
    assert len(first_package.snapshot.human_tasks) == 4
    assert first_package.snapshot.locked_provider_resources == []
    assert [item.gate_id for item in first_package.snapshot.workflow_topology.human_gates] == [
        DEMO_GATE_ID
    ]
