from __future__ import annotations

import re
from uuid import UUID, uuid5

from agent_contracts import (
    CapabilityGap,
    CustomerCustomizationRequest,
    CustomizationDecision,
    CustomizationMode,
    GraphEditProposal,
    PaperAnalysisConfig,
    ResourceDraft,
    ScopeExpansion,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.solutions import (
    BindNodeResourceCommand,
    GraphCommand,
    GraphValidationReport,
    UpdateNodeConfigCommand,
)

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.editing import GraphCommandCompiler, commands_from_instruction

CUSTOMIZATION_NAMESPACE = UUID("bed15235-018f-4ea1-ab1a-e0ad73dbf485")
RESOURCE_MARKERS = (
    "客户专属",
    "自定义规则",
    "专属规则",
    "分类体系",
    "业务术语",
    "custom rule",
    "taxonomy",
    "terminology",
)
COMPOSE_MARKERS = (
    "增加",
    "新增",
    "删除",
    "移除",
    "连接",
    "分支",
    "人工复核",
    "人工审核",
    "human review",
    "add",
    "remove",
    "connect",
    "branch",
)
GAP_MARKERS = (
    "接入新的",
    "新集成",
    "新ocr",
    "新的ocr",
    "专有解析器",
    "外部接口",
    "不存在的能力",
    "开发新能力",
    "new integration",
    "new capability",
)


class CustomerCustomizationEngine:
    def __init__(self, catalog: CapabilityCatalog) -> None:
        self.catalog = catalog
        self.compiler = GraphCommandCompiler(catalog)

    def analyze(
        self,
        *,
        request_id: str,
        workspace_id: str,
        request: CustomerCustomizationRequest,
        manifest: SolutionManifest,
    ) -> tuple[CustomizationDecision, GraphEditProposal]:
        if request.base_revision < 1:
            raise ValueError("customization requires an existing manifest revision")
        mode = self._classify(request.instruction)
        selected_blocks = self._selected_blocks(request, manifest)
        selected_nodes = self._selected_nodes(request, manifest, selected_blocks)
        if mode is CustomizationMode.CAPABILITY_GAP:
            gap = CapabilityGap(
                required_input=sorted(request.classifications),
                expected_output=request.acceptance_criteria,
                description=(
                    "The request requires a capability that is not in the visible locked catalog. "
                    "No placeholder node was generated."
                ),
            )
            decision = CustomizationDecision(
                request_id=request_id,
                mode=mode,
                rationale=gap.description,
                affected_block_ids=selected_blocks,
                affected_nodes=selected_nodes,
                capability_gap=gap,
            )
            proposal = GraphEditProposal(
                request_id=request_id,
                mode=mode,
                base_revision=request.base_revision,
                commands=[],
                manifest=manifest,
                affected_nodes=[],
                affected_block_ids=selected_blocks,
                change_summary=[gap.description],
                validation=GraphValidationReport(
                    valid=False,
                    errors=["CAPABILITY_GAP"],
                ),
                capability_gap=gap,
            )
            return decision, proposal

        working_manifest, migration_patch = self._normalize_paper_manifest(manifest)
        commands: list[GraphCommand] = []
        resource_drafts: list[ResourceDraft] = []
        if mode is CustomizationMode.CONFIGURE:
            commands.extend(
                self._configuration_commands(
                    request,
                    working_manifest,
                    selected_nodes=selected_nodes,
                )
            )
        elif mode is CustomizationMode.COMPOSE:
            commands.extend(
                commands_from_instruction(
                    working_manifest,
                    request.instruction,
                    selected_node_ids=selected_nodes,
                    catalog=self.catalog,
                )
            )
        else:
            draft, resource_command = self._resource_version(
                request_id=request_id,
                workspace_id=workspace_id,
                request=request,
                manifest=working_manifest,
            )
            resource_drafts.append(draft)
            commands.append(resource_command)
            commands.extend(
                self._configuration_commands(
                    request,
                    working_manifest,
                    selected_nodes=[
                        node.id
                        for node in working_manifest.nodes
                        if node.capability.id in {"paper.extraction-build", "paper.knowledge-build"}
                    ],
                    optional=True,
                )
            )

        candidate, command_patch, affected_nodes = self.compiler.apply(
            working_manifest,
            commands,
        )
        patch = [*migration_patch, *command_patch]
        affected_blocks = _blocks_for_nodes(manifest, affected_nodes)
        scope_expansion = self._scope_expansion(
            selected_blocks=selected_blocks,
            affected_blocks=affected_blocks,
            instruction=request.instruction,
            confirmed=request.scope_expansion_confirmed,
        )
        errors: list[str] = []
        if scope_expansion.required and not scope_expansion.confirmed:
            errors.append("CROSS_BLOCK_SCOPE_REQUIRES_SECOND_CONFIRMATION")
        decision = CustomizationDecision(
            request_id=request_id,
            mode=mode,
            rationale=self._rationale(mode, resource_drafts, commands),
            commands=commands,
            affected_block_ids=affected_blocks,
            affected_nodes=affected_nodes,
            scope_expansion=scope_expansion,
            resource_drafts=resource_drafts,
        )
        proposal = GraphEditProposal(
            request_id=request_id,
            mode=mode,
            base_revision=request.base_revision,
            commands=commands,
            patch=patch,
            manifest=candidate,
            affected_nodes=affected_nodes,
            affected_block_ids=affected_blocks,
            scope_expansion=scope_expansion,
            resource_drafts=resource_drafts,
            change_summary=[
                self._rationale(mode, resource_drafts, commands),
                "Prior evaluation evidence and solution locks are invalidated on apply.",
            ],
            validation=GraphValidationReport(
                valid=not errors,
                errors=errors,
                warnings=(
                    ["Resource drafts require maintainer approval before proposal apply."]
                    if resource_drafts
                    else []
                ),
            ),
        )
        return decision, proposal

    def _normalize_paper_manifest(
        self,
        manifest: SolutionManifest,
    ) -> tuple[SolutionManifest, list[dict[str, object]]]:
        """Return an explicitly patchable upgrade of legacy paper revisions.

        Persisted revisions are immutable, so compatibility cannot be implemented
        by silently weakening validation. The generated proposal first migrates
        legacy paper config aliases and stale capability hashes, then applies the
        requested customer commands. Applying the proposal records both changes
        in the next manifest revision.
        """

        data = manifest.model_dump(mode="json")
        patches: list[dict[str, object]] = []
        for index, node in enumerate(manifest.nodes):
            if not node.capability.id.startswith("paper."):
                continue
            capability = self.catalog.require(
                node.capability.id,
                node.capability.version,
            )
            current_ref = data["nodes"][index]["capability"]
            expected_ref = {
                "id": capability.id,
                "version": capability.version,
                "content_sha256": capability.content_sha256,
            }
            if current_ref != expected_ref:
                data["nodes"][index]["capability"] = expected_ref
                patches.append(
                    {
                        "op": "replace",
                        "path": f"/nodes/{index}/capability",
                        "value": expected_ref,
                    }
                )
            normalized_config = PaperAnalysisConfig.model_validate(
                node.config
            ).model_dump(mode="json")
            if data["nodes"][index]["config"] != normalized_config:
                data["nodes"][index]["config"] = normalized_config
                patches.append(
                    {
                        "op": "replace",
                        "path": f"/nodes/{index}/config",
                        "value": normalized_config,
                    }
                )
        return SolutionManifest.model_validate(data), patches

    @staticmethod
    def _classify(instruction: str) -> CustomizationMode:
        lowered = instruction.lower()
        if any(marker in lowered for marker in GAP_MARKERS):
            return CustomizationMode.CAPABILITY_GAP
        if any(marker in lowered for marker in RESOURCE_MARKERS):
            return CustomizationMode.RESOURCE_VERSION
        if any(marker in lowered for marker in COMPOSE_MARKERS):
            return CustomizationMode.COMPOSE
        return CustomizationMode.CONFIGURE

    @staticmethod
    def _selected_blocks(
        request: CustomerCustomizationRequest,
        manifest: SolutionManifest,
    ) -> list[str]:
        known = {block.id for block in manifest.business_blocks}
        unknown = set(request.selected_block_ids) - known
        if unknown:
            raise ValueError(f"unknown business blocks: {sorted(unknown)}")
        return list(dict.fromkeys(request.selected_block_ids))

    @staticmethod
    def _selected_nodes(
        request: CustomerCustomizationRequest,
        manifest: SolutionManifest,
        selected_blocks: list[str],
    ) -> list[str]:
        known = {node.id for node in manifest.nodes}
        unknown = set(request.selected_node_ids) - known
        if unknown:
            raise ValueError(f"unknown selected nodes: {sorted(unknown)}")
        nodes = list(request.selected_node_ids)
        for block in manifest.business_blocks:
            if block.id in selected_blocks:
                nodes.extend(block.node_ids)
        return list(dict.fromkeys(nodes))

    def _configuration_commands(
        self,
        request: CustomerCustomizationRequest,
        manifest: SolutionManifest,
        *,
        selected_nodes: list[str],
        optional: bool = False,
    ) -> list[GraphCommand]:
        request_text = _request_text(request)
        threshold = _threshold(request_text)
        depth = _depth(request_text)
        language = _language(request_text)
        max_evidence_links = _max_evidence_links(request_text)
        changes = {
            key: value
            for key, value in {
                "confidence_threshold": threshold,
                "analysis_depth": depth,
                "output_language": language,
                "max_evidence_links": max_evidence_links,
            }.items()
            if value is not None
        }
        if not changes:
            if optional:
                return []
            raise ValueError("configuration request did not identify an open schema field")
        targets = selected_nodes or [
            node.id for node in manifest.nodes if node.capability.id.startswith("paper.")
        ]
        commands: list[GraphCommand] = []
        node_by_id = {node.id: node for node in manifest.nodes}
        for node_id in targets:
            node = node_by_id[node_id]
            capability = self.catalog.require(
                node.capability.id,
                node.capability.version,
            )
            allowed = set(capability.customer_overridable_fields)
            applicable = {key: value for key, value in changes.items() if f"/{key}" in allowed}
            if not applicable:
                continue
            commands.append(
                UpdateNodeConfigCommand(
                    node_id=node_id,
                    config={**node.config, **applicable},
                )
            )
        if not commands and not optional:
            raise ValueError("selected nodes expose no requested configuration fields")
        return commands

    def _resource_version(
        self,
        *,
        request_id: str,
        workspace_id: str,
        request: CustomerCustomizationRequest,
        manifest: SolutionManifest,
    ) -> tuple[ResourceDraft, BindNodeResourceCommand]:
        target = next(
            (node for node in manifest.nodes if node.capability.id == "paper.knowledge-build"),
            None,
        )
        if target is None:
            raise ValueError("paper knowledge block is required for a rule resource version")
        draft_id = str(uuid5(CUSTOMIZATION_NAMESPACE, f"{workspace_id}:{request_id}:rules"))
        request_text = _request_text(request)
        content = {
            "instruction": request.instruction,
            "acceptance_criteria": request.acceptance_criteria,
            "classifications": request.classifications,
            "business_terms": request.business_terms,
            "confidence_threshold": _threshold(request_text) or 0.65,
            "low_confidence_action": (
                "human_review"
                if any(
                    marker in request_text.lower()
                    for marker in ("人工复核", "人工审核", "human review")
                )
                else "flag"
            ),
        }
        resource_id = f"workspace.{workspace_id}.paper-knowledge-rules"
        digest = content_sha256(content)
        proposed_version = f"1.0.0+{digest[:12]}"
        draft = ResourceDraft(
            id=draft_id,
            workspace_id=workspace_id,
            resource_id=resource_id,
            resource_type="policy",
            proposed_version=proposed_version,
            content=content,
            content_sha256=digest,
            target_node_id=target.id,
            target_slot="knowledge_rules",
        )
        return (
            draft,
            BindNodeResourceCommand(
                node_id=target.id,
                slot="knowledge_rules",
                resource={
                    "id": resource_id,
                    "version": draft.proposed_version,
                    "content_sha256": digest,
                },
            ),
        )

    @staticmethod
    def _scope_expansion(
        *,
        selected_blocks: list[str],
        affected_blocks: list[str],
        instruction: str,
        confirmed: bool,
    ) -> ScopeExpansion:
        expansion = sorted(set(affected_blocks) - set(selected_blocks))
        global_request = any(
            marker in instruction.lower()
            for marker in ("全局", "整个流程", "all blocks", "whole workflow")
        )
        required = bool(selected_blocks and expansion and not global_request)
        return ScopeExpansion(
            required=required,
            from_block_ids=selected_blocks,
            to_block_ids=expansion,
            reason=(
                "The requested change crosses the selected business-block boundary."
                if required
                else ""
            ),
            confirmed=confirmed if required else True,
        )

    @staticmethod
    def _rationale(
        mode: CustomizationMode,
        resource_drafts: list[ResourceDraft],
        commands: list[GraphCommand],
    ) -> str:
        if mode is CustomizationMode.RESOURCE_VERSION:
            return (
                "RESOURCE_VERSION + COMPOSE: create a workspace rule version, bind it to the "
                f"knowledge block, and apply {len(commands) - len(resource_drafts)} controlled "
                "configuration change(s)."
            )
        return f"{mode.value}: generated {len(commands)} deterministic graph command(s)."


def _blocks_for_nodes(manifest: SolutionManifest, node_ids: list[str]) -> list[str]:
    affected = set(node_ids)
    return [block.id for block in manifest.business_blocks if affected.intersection(block.node_ids)]


def _request_text(request: CustomerCustomizationRequest) -> str:
    return " ".join([request.instruction, *request.acceptance_criteria])


def _threshold(instruction: str) -> float | None:
    match = re.search(
        r"(?:confidence|置信度|阈值)[^\d]{0,12}(\d+(?:\.\d+)?)\s*%?",
        instruction,
        re.I,
    )
    if not match:
        return 0.65 if "低于阈值" in instruction else None
    value = float(match.group(1))
    if value > 1:
        value /= 100
    if not 0 <= value <= 1:
        raise ValueError("confidence threshold must be between 0 and 1")
    return value


def _depth(instruction: str) -> str | None:
    lowered = instruction.lower()
    if any(marker in lowered for marker in ("深度", "deep")):
        return "deep"
    if any(marker in lowered for marker in ("精简", "compact")):
        return "compact"
    if any(marker in lowered for marker in ("标准", "standard")):
        return "standard"
    return None


def _language(instruction: str) -> str | None:
    lowered = instruction.lower()
    if any(marker in lowered for marker in ("中文", "chinese", "zh-cn")):
        return "zh-CN"
    if any(marker in lowered for marker in ("英文", "english")):
        return "en"
    return None


def _max_evidence_links(instruction: str) -> int | None:
    match = re.search(
        r"(?:最多|maximum|max)?\s*([1-3])\s*(?:个|条)?\s*(?:证据|evidence)",
        instruction,
        re.I,
    )
    if not match:
        match = re.search(
            r"(?:证据|evidence)[^\d]{0,12}([1-3])",
            instruction,
            re.I,
        )
    return int(match.group(1)) if match else None
