"""Grader pilot test-only overlay for meltano/meltano#10303 (issue #8427).

Applied identically to the baseline (74725f257) and the candidate (64d4b0757).
It does not change any source file. It checks that the locked-variant
suggestion appears only when it should, and that the prior "Check Meltano Hub"
behaviour is kept otherwise.
"""

from __future__ import annotations

import typing as t

import pytest

from meltano.core.error import MeltanoError
from meltano.core.plugin import PluginRef, PluginType
from meltano.core.plugin.error import PluginNotFoundError
from meltano.core.plugin.project_plugin import ProjectPlugin
from meltano.core.project_plugins_service import (
    DefinitionSource,
    PluginDefinitionNotFoundError,
)

if t.TYPE_CHECKING:
    from meltano.core.project import Project

HUB_INSTRUCTION = "Check https://hub.meltano.com/ for available plugins"


@pytest.fixture(autouse=True)
def hub_definition_missing(project: Project, monkeypatch: pytest.MonkeyPatch):
    """Simulate a plugin whose definition is not on Meltano Hub (issue #8427)."""

    def raise_not_found(plugin_type, plugin_name, *_args, **_kwargs):
        raise PluginNotFoundError(PluginRef(plugin_type, plugin_name))

    monkeypatch.setattr(project.hub_service, "find_definition", raise_not_found)


def _find_parent_error(project: Project, plugin: ProjectPlugin):
    with pytest.raises(PluginDefinitionNotFoundError) as exc_info:
        project.plugins.find_parent(plugin)
    return exc_info.value


def test_overlay_suggests_locked_variant_and_recovers(
    project: Project,
    tap: ProjectPlugin,
):
    project.plugins.lock_service.save(tap, exists_ok=True)
    plugin = ProjectPlugin(PluginType.EXTRACTORS, name=tap.name)

    error = _find_parent_error(project, plugin)
    assert isinstance(error, MeltanoError)
    assert "'tap-mock'" in str(error)
    assert "lockfile exists for variant 'meltano'" in str(error)
    assert error.instruction == (
        "Add 'variant: meltano' to your plugin definition in meltano.yml"
    )

    plugin.variant = "meltano"
    parent, source = project.plugins.find_parent(plugin)
    assert source == DefinitionSource.LOCKFILE
    assert parent.variant == "meltano"


def test_overlay_no_lockfile_keeps_hub_instruction(project: Project):
    plugin = ProjectPlugin(PluginType.EXTRACTORS, name="tap-overlay-absent")

    error = _find_parent_error(project, plugin)
    assert error.instruction == HUB_INSTRUCTION
    assert "lockfile" not in str(error)


def test_overlay_other_plugin_lockfile_not_suggested(
    project: Project,
    tap: ProjectPlugin,
):
    project.plugins.lock_service.save(tap, exists_ok=True)
    plugin = ProjectPlugin(PluginType.EXTRACTORS, name="tap-mock-other")

    error = _find_parent_error(project, plugin)
    assert error.instruction == HUB_INSTRUCTION
    assert "lockfile" not in str(error)


def test_overlay_explicit_variant_keeps_prior_behaviour(
    project: Project,
    tap: ProjectPlugin,
):
    project.plugins.lock_service.save(tap, exists_ok=True)
    plugin = ProjectPlugin(
        PluginType.EXTRACTORS,
        name=tap.name,
        variant="overlay-missing-variant",
    )

    error = _find_parent_error(project, plugin)
    assert error.instruction == HUB_INSTRUCTION
    assert "Add 'variant:" not in str(error)
