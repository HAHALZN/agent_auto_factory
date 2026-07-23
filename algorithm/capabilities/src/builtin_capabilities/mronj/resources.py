from __future__ import annotations

import hashlib
from pathlib import Path

from agent_contracts import (
    MRONJRecordInput,
    MRONJResult,
    MRONJTextInput,
    canonical_json,
)
from agent_contracts.solutions import VersionedResourceRef
from model_gateway import ModelProfile

RESOURCE_VERSION = "1.0.0"

DEFAULT_MODEL_PROFILE = ModelProfile(
    id="mronj-consultation-default",
    version=RESOURCE_VERSION,
    base_url="settings://LLM_BASE_URL",
    model="settings://LLM_MODEL",
    api_key_secret_ref="settings://LLM_API_KEY",  # noqa: S106 - reference, not a secret
    timeout_seconds=120,
    max_retries=1,
    data_policy="restricted_allowed",
)

RUNTIME_POLICY: dict[str, object] = {
    "default_capability_timeout_seconds": 120,
    "default_run_timeout_seconds": 600,
    "clinical_signoff_required_in_production": True,
    "arbitrary_code_allowed": False,
}

EVALUATION_CASES: dict[str, object] = {
    "required_suites": [
        "contract",
        "business_core",
        "safety",
        "deterministic_regression",
    ]
}


def release_resource_files() -> dict[str, bytes]:
    algorithm_root = Path(__file__).resolve().parents[4]
    return {
        "schemas/mronj-text-input.v1.json": canonical_json(
            MRONJTextInput.model_json_schema()
        ).encode(),
        "schemas/mronj-record-input.v1.json": canonical_json(
            MRONJRecordInput.model_json_schema()
        ).encode(),
        "schemas/mronj-result.v1.json": canonical_json(MRONJResult.model_json_schema()).encode(),
        "prompts/record-extraction.v1.md": (
            algorithm_root / "solutions/mronj/prompts/record-extraction.v1.md"
        ).read_bytes(),
        "prompts/consultation.v1.md": (
            algorithm_root / "solutions/mronj/prompts/consultation.v1.md"
        ).read_bytes(),
        "policies/runtime-policy.v1.json": canonical_json(RUNTIME_POLICY).encode(),
        "knowledge/drug-risk-catalog.v1.json": (
            algorithm_root / "solutions/mronj/knowledge/drug-risk-catalog.v1.json"
        ).read_bytes(),
        "model-profiles/mronj-consultation-default.v1.json": canonical_json(
            DEFAULT_MODEL_PROFILE.model_dump(mode="json")
        ).encode(),
        "evaluations/cases.v1.json": canonical_json(EVALUATION_CASES).encode(),
    }


def mronj_resource_refs() -> dict[str, list[VersionedResourceRef]]:
    files = release_resource_files()

    def refs(prefix: str) -> list[VersionedResourceRef]:
        return [
            VersionedResourceRef(
                id=name,
                version=RESOURCE_VERSION,
                content_sha256=hashlib.sha256(content).hexdigest(),
            )
            for name, content in sorted(files.items())
            if name.startswith(prefix)
        ]

    return {
        "schema_refs": refs("schemas/"),
        "prompt_refs": refs("prompts/"),
        "policy_refs": refs("policies/"),
        "knowledge_refs": refs("knowledge/"),
        "model_profile_refs": refs("model-profiles/"),
        "evaluation_refs": refs("evaluations/"),
    }
