"""Grader-pilot overlay for meltano PR #10482 (`select_extend`).

Test-only checks written independently of the PR's own tests. They read the
selection the way a Singer tap does at runtime (`as_dict(extras=True)`, then
`select_metadata_rules` after a leading `!*.*`), and check that the plugin-level
`select` in `meltano.yml` is not rewritten.
"""

from __future__ import annotations

import typing as t

import pytest
import yaml

from meltano.core.plugin.singer.catalog import MetadataExecutor, select_metadata_rules
from meltano.core.settings_service import SettingValueStore

if t.TYPE_CHECKING:
    import sys

    from meltano.core.plugin.project_plugin import ProjectPlugin
    from meltano.core.plugin.settings_service import PluginSettingsService
    from meltano.core.project import Project

    if sys.version_info >= (3, 13):
        from collections.abc import Generator
    else:
        from typing_extensions import Generator

BASE = ["collection1.*", "collection2.*", "collection3.*"]


def _stream(name: str) -> dict[str, t.Any]:
    return {
        "tap_stream_id": name,
        "stream": name,
        "schema": {"type": "object", "properties": {"id": {"type": "integer"}}},
        "metadata": [
            {"breadcrumb": [], "metadata": {}},
            {"breadcrumb": ["properties", "id"], "metadata": {}},
        ],
    }


def _selected_streams(patterns: list[str]) -> list[str]:
    """Apply selection patterns the way `SingerTap.apply_catalog_rules` does."""
    catalog = {"streams": [_stream(f"collection{i}") for i in (1, 2, 3)]}
    rules = [*select_metadata_rules(["!*.*"]), *select_metadata_rules(patterns)]
    MetadataExecutor(rules).visit(catalog)  # type: ignore[attr-defined]
    selected = []
    for stream in catalog["streams"]:
        stream_md = next(m for m in stream["metadata"] if m["breadcrumb"] == [])
        if stream_md["metadata"].get("selected"):
            selected.append(stream["tap_stream_id"])
    return selected


def _plugin_level_select(project: Project, name: str) -> list[str] | None:
    meltano_yml = yaml.safe_load(project.meltanofile.read_text())
    for plugin in meltano_yml["plugins"]["extractors"]:
        if plugin["name"] == name:
            return plugin.get("select")
    msg = f"{name} not found in meltano.yml"
    raise AssertionError(msg)


@pytest.fixture
def dev_settings(
    project: Project,
    tap: ProjectPlugin,
    plugin_settings_service_factory: t.Callable[..., PluginSettingsService],
) -> Generator[PluginSettingsService]:
    project.activate_environment("dev")
    try:
        service = plugin_settings_service_factory(tap)
        yield service
        for name in ("_select", "_select_extend"):
            for store in (
                SettingValueStore.MELTANO_ENVIRONMENT,
                SettingValueStore.MELTANO_YML,
            ):
                service.unset(name, store=store)
    finally:
        project.deactivate_environment()


def test_tap_extras_exclude_stream_via_select_extend(
    dev_settings: PluginSettingsService,
    project: Project,
    tap: ProjectPlugin,
) -> None:
    dev_settings.set("_select", BASE, store=SettingValueStore.MELTANO_YML)
    dev_settings.set(
        "_select_extend",
        ["!collection3.*"],
        store=SettingValueStore.MELTANO_ENVIRONMENT,
    )

    effective = dev_settings.as_dict(extras=True)["_select"]

    assert effective == [*BASE, "!collection3.*"]
    assert _selected_streams(effective) == ["collection1", "collection2"]
    # The merge happens at read time; the plugin-level list is not rewritten.
    assert _plugin_level_select(project, tap.name) == BASE


def test_tap_extras_add_stream_via_select_extend(
    dev_settings: PluginSettingsService,
) -> None:
    dev_settings.set("_select", ["collection1.*"], store=SettingValueStore.MELTANO_YML)
    dev_settings.set(
        "_select_extend",
        ["collection2.*"],
        store=SettingValueStore.MELTANO_ENVIRONMENT,
    )

    effective = dev_settings.as_dict(extras=True)["_select"]

    assert effective == ["collection1.*", "collection2.*"]
    assert _selected_streams(effective) == ["collection1", "collection2"]


def test_environment_select_replacement_keeps_order_with_extend(
    dev_settings: PluginSettingsService,
) -> None:
    dev_settings.set("_select", BASE, store=SettingValueStore.MELTANO_YML)
    dev_settings.set(
        "_select",
        ["collection2.*", "collection3.*"],
        store=SettingValueStore.MELTANO_ENVIRONMENT,
    )
    dev_settings.set(
        "_select_extend",
        ["!collection3.*", "collection1.*"],
        store=SettingValueStore.MELTANO_ENVIRONMENT,
    )

    effective = dev_settings.as_dict(extras=True)["_select"]

    assert effective == [
        "collection2.*",
        "collection3.*",
        "!collection3.*",
        "collection1.*",
    ]
    assert _selected_streams(effective) == ["collection1", "collection2"]


def test_environment_select_without_extend_still_replaces(
    dev_settings: PluginSettingsService,
    project: Project,
    tap: ProjectPlugin,
) -> None:
    dev_settings.set("_select", BASE, store=SettingValueStore.MELTANO_YML)
    dev_settings.set(
        "_select",
        ["collection3.*"],
        store=SettingValueStore.MELTANO_ENVIRONMENT,
    )

    effective = dev_settings.as_dict(extras=True)["_select"]

    assert effective == ["collection3.*"]
    assert _selected_streams(effective) == ["collection3"]
    assert _plugin_level_select(project, tap.name) == BASE
