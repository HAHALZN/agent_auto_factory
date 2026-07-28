from agent_contracts.schemas import export_public_schemas


def test_public_contract_bundle_is_strict_and_versioned() -> None:
    schemas = export_public_schemas()
    expected = {
        "RequirementSpec",
        "CapabilityManifest",
        "SolutionManifest",
        "SolutionLock",
        "InvocationEnvelope",
        "CapabilityResult",
        "RunEvent",
    }
    assert set(schemas) == expected
    assert all(schema.get("additionalProperties") is False for schema in schemas.values())
