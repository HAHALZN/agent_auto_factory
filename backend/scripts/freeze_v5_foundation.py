"""Render and verify the canonical V5 Foundation attestation."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agent_contracts import (
    DatasetAdjudication,
    DatasetItem,
    DatasetReview,
    ExecutionPlanSnapshot,
    FixtureEntryV5,
    FixtureManifestV5,
    FoundationManifestV5,
    HumanTaskSubmissionV5,
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ProcessCaptureEvent,
    PromotionEvaluation,
    ReferenceDataset,
    RuntimeDebuggerV5View,
    WorkflowBuildCandidate,
    WorkflowGraphV5,
    WorkflowRevision,
    WorkflowRunQueueV5View,
    canonical_json,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_ROOT = PROJECT_ROOT / "contracts/fixtures/v5/foundation"
FIXTURE_MANIFEST = PROJECT_ROOT / "contracts/fixtures/v5/foundation-manifest.json"
FOUNDATION_MANIFEST = PROJECT_ROOT / "contracts/foundation/v5-foundation.json"
CONTROL_HEAD = "0027_v5_foundation"
ALGORITHM_HEAD = "0009_v5_foundation"
OPENAPI_NAMES = (
    "algorithm-api.json",
    "capability-worker.json",
    "control-api.json",
    "runtime-api.json",
)
TYPESCRIPT_NAMES = (
    "algorithm-api.ts",
    "capability-worker.ts",
    "control-api.ts",
    "runtime-api.ts",
)
GIT = shutil.which("git") or "/usr/bin/git"
FIXTURE_NAMES = (
    "execution-plan-snapshot.v5.json",
    "human-build-candidate.v5.json",
    "locked-provider-execution.v5.json",
    "process-capture.v5.json",
    "promotion-evaluation.v5.json",
    "reference-dataset.v5.json",
    "runtime-debugger.v5.json",
    "workflow-graph.v5.json",
    "workflow-revision.v5.json",
)


def _canonical_json_bytes(path: Path) -> bytes:
    value = json.loads(path.read_text(encoding="utf-8"))
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _normalized_bytes(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def canonical_file_set_hash(
    paths: Sequence[Path], *, root: Path = PROJECT_ROOT
) -> str:
    lines: list[bytes] = []
    for path in sorted(paths, key=lambda item: item.relative_to(root).as_posix()):
        data = _canonical_json_bytes(path) if path.suffix == ".json" else _normalized_bytes(path)
        digest = hashlib.sha256(data).hexdigest()
        relative = path.relative_to(root).as_posix()
        lines.append(f"{relative}\0{digest}\n".encode())
    return hashlib.sha256(b"".join(lines)).hexdigest()


def _validate_fixture(path: Path) -> str:
    payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    name = path.name
    if name == "workflow-graph.v5.json":
        WorkflowGraphV5.model_validate(payload)
    elif name == "workflow-revision.v5.json":
        WorkflowRevision.model_validate(payload)
    elif name == "human-build-candidate.v5.json":
        WorkflowBuildCandidate.model_validate(payload)
    elif name == "execution-plan-snapshot.v5.json":
        ExecutionPlanSnapshot.model_validate(payload)
    elif name == "process-capture.v5.json":
        ProcessCaptureEvent.model_validate(payload)
    elif name == "promotion-evaluation.v5.json":
        PromotionEvaluation.model_validate(payload)
    elif name == "locked-provider-execution.v5.json":
        if set(payload) != {"schema_version", "request", "result"}:
            raise ValueError("locked execution fixture has unexpected fields")
        LockedProviderExecutionRequest.model_validate(payload["request"])
        LockedProviderExecutionResult.model_validate(payload["result"])
    elif name == "runtime-debugger.v5.json":
        if set(payload) != {"schema_version", "queue", "submissions", "debugger"}:
            raise ValueError("runtime debugger fixture has unexpected fields")
        WorkflowRunQueueV5View.model_validate(payload["queue"])
        for item in payload["submissions"]:
            HumanTaskSubmissionV5.model_validate(item)
        RuntimeDebuggerV5View.model_validate(payload["debugger"])
    elif name == "reference-dataset.v5.json":
        if set(payload) != {
            "schema_version",
            "dataset",
            "items",
            "reviews",
            "adjudications",
        }:
            raise ValueError("reference Dataset fixture has unexpected fields")
        ReferenceDataset.model_validate(payload["dataset"])
        for item in payload["items"]:
            DatasetItem.model_validate(item)
        for item in payload["reviews"]:
            DatasetReview.model_validate(item)
        for item in payload["adjudications"]:
            DatasetAdjudication.model_validate(item)
    else:
        raise ValueError(f"unexpected Foundation fixture: {name}")
    schema_id = payload.get("schema_version")
    if not isinstance(schema_id, str) or not schema_id.endswith(".v5"):
        raise ValueError(f"{name} has no literal V5 schema_version")
    return schema_id


def _fixture_paths() -> list[Path]:
    paths = [FIXTURE_ROOT / name for name in FIXTURE_NAMES]
    missing = [path for path in paths if not path.is_file()]
    if missing:
        names = ", ".join(path.name for path in missing)
        raise FileNotFoundError(f"missing V5 Foundation fixtures: {names}")
    extras = sorted(path.name for path in FIXTURE_ROOT.glob("*.json") if path not in paths)
    if extras:
        raise ValueError(f"unexpected V5 Foundation fixtures: {', '.join(extras)}")
    return paths


def render_fixture_manifest(foundation_commit: str) -> str:
    files = []
    for path in _fixture_paths():
        schema_id = _validate_fixture(path)
        digest = hashlib.sha256(_canonical_json_bytes(path)).hexdigest()
        files.append(
            FixtureEntryV5(
                path=path.relative_to(PROJECT_ROOT).as_posix(),
                schema_id=schema_id,
                content_sha256=digest,
            )
        )
    manifest = FixtureManifestV5(
        foundation_commit=foundation_commit,
        files=sorted(files, key=lambda item: item.path),
    )
    return canonical_json(manifest) + "\n"


def _fixture_manifest_hash(rendered: str) -> str:
    canonical = json.dumps(
        json.loads(rendered),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def render_foundation_manifest(foundation_commit: str) -> str:
    fixture_manifest = render_fixture_manifest(foundation_commit)
    manifest = FoundationManifestV5(
        foundation_commit=foundation_commit,
        contract_schema_hash=canonical_file_set_hash(
            sorted((PROJECT_ROOT / "contracts/schemas").glob("*.v5.json"))
        ),
        control_database_migration_head=CONTROL_HEAD,
        algorithm_database_migration_head=ALGORITHM_HEAD,
        openapi_schema_hash=canonical_file_set_hash(
            [PROJECT_ROOT / "contracts/openapi" / name for name in OPENAPI_NAMES]
        ),
        typescript_generated_types_hash=canonical_file_set_hash(
            [PROJECT_ROOT / "frontend/console/src/generated" / name for name in TYPESCRIPT_NAMES]
        ),
        foundation_fixture_manifest_hash=_fixture_manifest_hash(fixture_manifest),
    )
    return canonical_json(manifest) + "\n"


def write(foundation_commit: str) -> None:
    FIXTURE_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    FOUNDATION_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE_MANIFEST.write_text(
        render_fixture_manifest(foundation_commit), encoding="utf-8"
    )
    FOUNDATION_MANIFEST.write_text(
        render_foundation_manifest(foundation_commit), encoding="utf-8"
    )


def _alembic_head(*, algorithm: bool) -> str:
    command = ["uv", "run", "alembic"]
    if algorithm:
        command.extend(["-c", "algorithm/alembic.ini"])
    command.append("heads")
    result = subprocess.run(  # noqa: S603
        command,
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    heads = [line.split()[0] for line in result.stdout.splitlines() if line.strip()]
    if len(heads) != 1:
        raise RuntimeError(f"expected one Alembic head, found: {heads}")
    return heads[0]


def _git(*args: str) -> str:
    return subprocess.run(  # noqa: S603
        [GIT, *args],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def check(expected_parent: str | None = None) -> None:
    if not FIXTURE_MANIFEST.is_file() or not FOUNDATION_MANIFEST.is_file():
        raise RuntimeError("V5 Foundation manifests are missing")
    foundation = FoundationManifestV5.model_validate_json(
        FOUNDATION_MANIFEST.read_text(encoding="utf-8")
    )
    expected_fixture = render_fixture_manifest(foundation.foundation_commit)
    expected_foundation = render_foundation_manifest(foundation.foundation_commit)
    drift = []
    if FIXTURE_MANIFEST.read_text(encoding="utf-8") != expected_fixture:
        drift.append(FIXTURE_MANIFEST.relative_to(PROJECT_ROOT).as_posix())
    if FOUNDATION_MANIFEST.read_text(encoding="utf-8") != expected_foundation:
        drift.append(FOUNDATION_MANIFEST.relative_to(PROJECT_ROOT).as_posix())
    if drift:
        raise RuntimeError(f"V5 Foundation drift: {', '.join(drift)}")
    fixture = FixtureManifestV5.model_validate_json(expected_fixture)
    if fixture.foundation_commit != foundation.foundation_commit:
        raise RuntimeError("V5 Foundation commit mismatch")
    if _alembic_head(algorithm=False) != CONTROL_HEAD:
        raise RuntimeError("Control database migration head drift")
    if _alembic_head(algorithm=True) != ALGORITHM_HEAD:
        raise RuntimeError("Algorithm database migration head drift")
    if expected_parent is not None:
        if _git("rev-parse", "HEAD^") != expected_parent:
            raise RuntimeError("Foundation attestation parent mismatch")
    else:
        subprocess.run(  # noqa: S603
            [GIT, "merge-base", "--is-ancestor", foundation.foundation_commit, "HEAD"],
            cwd=PROJECT_ROOT,
            check=True,
            capture_output=True,
        )
    print("V5 foundation check passed")


def main() -> None:
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", action="store_true")
    action.add_argument("--check", action="store_true")
    parser.add_argument("--foundation-commit")
    parser.add_argument("--expected-parent")
    options = parser.parse_args()
    if options.write:
        if not options.foundation_commit:
            parser.error("--write requires --foundation-commit")
        write(options.foundation_commit)
    else:
        check(options.expected_parent)


if __name__ == "__main__":
    main()
