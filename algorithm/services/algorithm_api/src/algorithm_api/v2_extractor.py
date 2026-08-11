from __future__ import annotations

import json

from agent_contracts import RequirementContextRevision
from algorithm_core.v2_orchestrator import (
    DeterministicRequirementExtractor,
    RequirementExtraction,
)
from model_gateway import ModelGateway, ModelGatewayError, ModelProfile


class StructuredRequirementExtractor:
    def __init__(self, gateway: ModelGateway, profile: ModelProfile) -> None:
        self.gateway = gateway
        self.profile = profile
        self.fallback = DeterministicRequirementExtractor()

    async def extract(
        self,
        *,
        message: str,
        context: RequirementContextRevision | None,
    ) -> RequirementExtraction:
        active = context.active_facts() if context else {}
        try:
            response = await self.gateway.structured_generate(
                profile=self.profile,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Extract only explicit, reusable business requirement facts for an "
                            "Agent creation platform. Use generic dotted keys whose first segment "
                            "is one of goal, input, output, runtime, delivery, quality, policy, "
                            "authorization, budget, or failure. Never produce graph nodes, edges, "
                            "capability IDs, prompts, or code. Mark facts confirmed only when the "
                            "user explicitly stated them; otherwise mark them proposed. Keep the "
                            "understanding concise and in the user's language. Facts quoted or "
                            "paraphrased from the message use source_type=user; do not claim model "
                            "inferences as user facts. Explicit ordered business stages introduced "
                            "by list syntax such as 包括, 包含, or 步骤为 must be recorded in "
                            "goal.steps as an ordered string_list. For example, '包括论文爬取，"
                            "论文理解，论文存储' means the ordered goal.steps values are "
                            "论文爬取, 论文理解, and 论文存储. "
                            "These are business stages, never capability IDs or technical graph "
                            "nodes. Do not infer any stage the user did not state."
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "message": message,
                                "active_facts": {
                                    key: fact.value for key, fact in active.items()
                                },
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
                output_schema=RequirementExtraction.model_json_schema(),
            )
            return RequirementExtraction.model_validate(response.output)
        except (ModelGatewayError, ValueError, TypeError):
            return await self.fallback.extract(message=message, context=context)
