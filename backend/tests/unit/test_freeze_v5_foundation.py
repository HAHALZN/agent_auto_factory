from __future__ import annotations

import json
from pathlib import Path

import pytest
from agent_contracts import FixtureManifestV5, FoundationManifestV5

from backend.scripts.freeze_v5_foundation import (
    FIXTURE_NAMES,
    canonical_file_set_hash,
    render_fixture_manifest,
    render_foundation_manifest,
)


def test_file_set_hash_is_path_sorted_and_json_format_independent(
    tmp_path: Path,
) -> None:
    first_path = tmp_path / "b.json"
    second_path = tmp_path / "a.json"
    first_path.write_text(json.dumps({"b": 2, "a": 1}, indent=4), encoding="utf-8")
    second_path.write_text(json.dumps({"z": 0}), encoding="utf-8")
    first = canonical_file_set_hash([first_path, second_path], root=tmp_path)
    first_path.write_text(json.dumps({"a": 1, "b": 2}, indent=1), encoding="utf-8")
    second = canonical_file_set_hash([second_path, first_path], root=tmp_path)
    assert first == second


def test_manifest_freezes_required_fields() -> None:
    manifest = FoundationManifestV5.model_validate_json(
        render_foundation_manifest("a" * 40)
    )
    assert manifest.control_database_migration_head == "0027_v5_foundation"
    assert manifest.algorithm_database_migration_head == "0009_v5_foundation"


def test_fixture_manifest_validates_exact_nine_fixture_set() -> None:
    manifest = FixtureManifestV5.model_validate_json(
        render_fixture_manifest("a" * 40)
    )
    assert len(manifest.files) == 9
    assert [Path(item.path).name for item in manifest.files] == sorted(FIXTURE_NAMES)
    assert all(item.schema_id.endswith(".v5") for item in manifest.files)


def test_fixture_validation_rejects_tampered_resource_hash(tmp_path: Path) -> None:
    from backend.scripts import freeze_v5_foundation as freeze

    source = freeze.FIXTURE_ROOT / "workflow-revision.v5.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["content_hash"] = "0" * 64
    target = tmp_path / source.name
    target.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="content hash"):
        freeze._validate_fixture(target)
