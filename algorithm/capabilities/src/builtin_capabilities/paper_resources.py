from __future__ import annotations

from dataclasses import dataclass

from agent_contracts import content_sha256
from agent_contracts.base import JsonObject
from agent_contracts.solutions import VersionedResourceRef


@dataclass(frozen=True)
class PaperModelResource:
    id: str
    version: str
    prompt: str
    output_schema: JsonObject

    @property
    def ref(self) -> VersionedResourceRef:
        return VersionedResourceRef(
            id=self.id,
            version=self.version,
            content_sha256=content_sha256(
                {
                    "id": self.id,
                    "version": self.version,
                    "prompt": self.prompt,
                    "output_schema": self.output_schema,
                }
            ),
        )


PAPER_BLOCK_CLASSIFIER = PaperModelResource(
    id="paper.block-classifier",
    version="1.0.0",
    prompt=(
        "Classify a paper chunk without inventing facts. Return a concise summary, concepts, "
        "claims, methods, entities, and calibrated confidence. Every claim must be grounded in "
        "the supplied chunk."
    ),
    output_schema={
        "type": "object",
        "properties": {
            "summary": {"type": "string", "minLength": 1},
            "concepts": {"type": "array", "items": {"type": "string"}},
            "claims": {"type": "array", "items": {"type": "string"}},
            "methods": {"type": "array", "items": {"type": "string"}},
            "entities": {"type": "array", "items": {"type": "string"}},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["summary", "concepts", "claims", "methods", "entities", "confidence"],
        "additionalProperties": False,
    },
)

PAPER_SECTION_ANALYSIS = PaperModelResource(
    id="paper.section-analysis",
    version="1.0.0",
    prompt=(
        "Analyze a paper section using only the supplied chunk summaries. Return its purpose, "
        "findings, limitations, and calibrated confidence."
    ),
    output_schema={
        "type": "object",
        "properties": {
            "purpose": {"type": "string"},
            "findings": {"type": "array", "items": {"type": "string"}},
            "limitations": {"type": "array", "items": {"type": "string"}},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["purpose", "findings", "limitations", "confidence"],
        "additionalProperties": False,
    },
)

PAPER_RELATION_CLASSIFIER = PaperModelResource(
    id="paper.relation-classifier",
    version="1.0.0",
    prompt=(
        "Classify the relation between two adjacent paper chunks. Use one of supports, "
        "contradicts, extends, uses, compares, precedes, or related."
    ),
    output_schema={
        "type": "object",
        "properties": {
            "relation_type": {
                "enum": [
                    "supports",
                    "contradicts",
                    "extends",
                    "uses",
                    "compares",
                    "precedes",
                    "related",
                ]
            },
            "description": {"type": "string"},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["relation_type", "description", "confidence"],
        "additionalProperties": False,
    },
)

PAPER_SYNTHESIS = PaperModelResource(
    id="paper.synthesis",
    version="1.0.0",
    prompt=(
        "Synthesize a concise paper analysis from the supplied grounded knowledge statements. "
        "Do not introduce facts without evidence."
    ),
    output_schema={
        "type": "object",
        "properties": {"summary": {"type": "string", "minLength": 1}},
        "required": ["summary"],
        "additionalProperties": False,
    },
)

PAPER_MODEL_RESOURCES = (
    PAPER_BLOCK_CLASSIFIER,
    PAPER_SECTION_ANALYSIS,
    PAPER_RELATION_CLASSIFIER,
    PAPER_SYNTHESIS,
)


def paper_model_resource_refs() -> list[VersionedResourceRef]:
    return [resource.ref for resource in PAPER_MODEL_RESOURCES]
