from __future__ import annotations

from agent_contracts import CapabilityKind, CapabilityManifest, CapabilityStatus, content_sha256


def builtin_manifests() -> list[CapabilityManifest]:
    manifests = [
        _manifest(
            "file.inspect",
            CapabilityKind.TOOL,
            requires=["message", "artifact_payload"],
            provides=["message", "artifact_payload", "file_profile"],
        ),
        _manifest(
            "document.text-extract",
            CapabilityKind.TOOL,
            requires=["message", "artifact_payload", "file_profile"],
            provides=["message", "extracted_content"],
        ),
        _manifest(
            "mronj.profile-extract",
            CapabilityKind.AGENT,
            requires=["message"],
            provides=["patient_profile"],
        ),
        _manifest(
            "mronj.profile-extract",
            CapabilityKind.AGENT,
            version="1.0.1",
            executor_ref="mronj.profile-extract.v1.0.1",
            requires=["message"],
            provides=["patient_profile"],
        ),
        _manifest(
            "structured-data.validate",
            CapabilityKind.TOOL,
            requires=["patient_profile"],
            provides=["patient_profile", "profile_validation"],
        ),
        _manifest(
            "mronj.risk-score",
            CapabilityKind.TOOL,
            requires=["patient_profile"],
            provides=["patient_profile", "profile_validation", "risk_assessment"],
        ),
        _manifest(
            "mronj.consultation-generate",
            CapabilityKind.AGENT,
            requires=["patient_profile", "risk_assessment"],
            provides=[
                "patient_profile",
                "profile_validation",
                "risk_assessment",
                "consultation",
                "degraded",
                "generation_mode",
            ],
        ),
        _manifest(
            "response.compose",
            CapabilityKind.TASK,
            requires=["patient_profile", "profile_validation", "risk_assessment", "consultation"],
            provides=["result"],
        ),
        _manifest(
            "llm.structured-generate",
            CapabilityKind.AGENT,
            requires=["prompt", "schema"],
            provides=["structured_output"],
        ),
        _manifest(
            "evaluation.schema-validity",
            CapabilityKind.EVALUATOR,
            requires=["candidate", "schema"],
            provides=["evaluation"],
        ),
        _manifest(
            "evaluation.rule-assertion",
            CapabilityKind.EVALUATOR,
            requires=["candidate", "assertions"],
            provides=["evaluation"],
        ),
    ]
    return [
        manifest.model_copy(update={"content_sha256": content_sha256(manifest)})
        for manifest in manifests
    ]


def _manifest(
    capability_id: str,
    kind: CapabilityKind,
    *,
    version: str = "1.0.0",
    executor_ref: str | None = None,
    requires: list[str],
    provides: list[str],
) -> CapabilityManifest:
    return CapabilityManifest(
        id=capability_id,
        version=version,
        owner="platform",
        kind=kind,
        status=CapabilityStatus.STABLE,
        description=f"Built-in {capability_id} capability",
        input_schema=_state_schema(requires),
        output_schema=_state_schema(provides),
        executor_ref=executor_ref or capability_id,
        requires=requires,
        provides=provides,
        idempotency="inherent",
        quality_gates=[],
    )


def _state_schema(required: list[str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {name: {} for name in required},
        "required": required,
        "additionalProperties": True,
    }
