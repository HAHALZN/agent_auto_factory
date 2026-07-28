from __future__ import annotations

from builtin_capabilities.catalog import builtin_manifests


def test_builtin_capabilities_provide_chinese_copy() -> None:
    """Every built-in capability remains understandable without a frontend ID map."""

    manifests = builtin_manifests()

    assert manifests
    assert all(manifest.i18n.get("zh-CN") for manifest in manifests)
    assert next(manifest for manifest in manifests if manifest.id == "artifact.bind").i18n[
        "zh-CN"
    ].display_name == "接收上传文件"


def test_builtin_capability_primary_copy_is_english() -> None:
    """Chinese is localized display copy, never the canonical manifest content."""

    primary_text = [
        value
        for manifest in builtin_manifests()
        for value in [
            manifest.display_name,
            manifest.description,
            *manifest.tags,
            *manifest.business_examples,
        ]
    ]

    assert not any(
        "\u4e00" <= character <= "\u9fff"
        for value in primary_text
        for character in value
    )
