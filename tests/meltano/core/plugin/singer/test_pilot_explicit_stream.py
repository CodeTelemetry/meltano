"""Grader pilot overlay for meltano/meltano#6147 (PR #10244).

Test-only overlay: the same assertions run unchanged against the baseline
(2b65e99de) and the candidate (93f69f847). Uses a synthetic discovered catalog.
"""

from __future__ import annotations

import json
import logging
import typing as t

import pytest
import structlog

from meltano.core.plugin import PluginType
from meltano.core.plugin.error import PluginExecutionError

if t.TYPE_CHECKING:
    from collections.abc import Callable

    from meltano.core.plugin.project_plugin import ProjectPlugin
    from meltano.core.plugin.singer import SingerTap
    from meltano.core.plugin_invoker import PluginInvoker
    from meltano.core.project_add_service import ProjectAddService

DISCOVERED: dict[str, t.Any] = {
    "streams": [
        {
            "tap_stream_id": "users",
            "schema": {
                "type": "object",
                "properties": {"id": {"type": "integer"}},
            },
            "metadata": [
                {"breadcrumb": [], "metadata": {"inclusion": "available"}},
                {
                    "breadcrumb": ["properties", "id"],
                    "metadata": {"inclusion": "available"},
                },
            ],
        },
    ],
}

MISSING_MSG = r"requires stream `orders`, but it was not found in the catalog"


class TestPilotExplicitStreamSelection:
    @pytest.fixture(scope="class")
    @classmethod
    def subject(cls, project_add_service: ProjectAddService) -> SingerTap:
        return project_add_service.add(PluginType.EXTRACTORS, "tap-mock")

    @pytest.fixture(scope="class", autouse=True)
    @classmethod
    def fixture_configure_structlog(cls) -> None:
        structlog.stdlib.recreate_defaults(log_level=logging.INFO)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "select",
        (["orders"], ["orders.*"], ["users", "orders"]),
        ids=("literal", "stream-star", "mixed-with-present"),
    )
    async def test_missing_explicit_stream_is_fatal(
        self,
        session,
        plugin_invoker_factory: Callable[[ProjectPlugin], PluginInvoker],
        subject: SingerTap,
        monkeypatch: pytest.MonkeyPatch,
        select: list[str],
    ) -> None:
        invoker = plugin_invoker_factory(subject)
        monkeypatch.setitem(invoker.settings_service.config_override, "_select", select)

        async with invoker.prepared(session):
            catalog_path = invoker.files["catalog"]
            original = json.dumps(DISCOVERED)
            catalog_path.write_text(original)

            with pytest.raises(PluginExecutionError, match=MISSING_MSG):
                await subject.apply_catalog_rules(invoker)

            # The discovered catalog is preserved, unmodified, on failure
            assert catalog_path.exists()
            assert catalog_path.read_text() == original

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "select",
        (
            ["orders.id"],
            ["orders*.*"],
            ["ord?rs"],
            ["!orders.*"],
            ["!orders"],
            ["users"],
            ["users.*"],
        ),
        ids=(
            "property-only",
            "wildcard",
            "magic-question",
            "negated-star",
            "negated-literal",
            "present-literal",
            "present-star",
        ),
    )
    async def test_non_explicit_or_present_stays_nonfatal(
        self,
        session,
        plugin_invoker_factory: Callable[[ProjectPlugin], PluginInvoker],
        subject: SingerTap,
        monkeypatch: pytest.MonkeyPatch,
        select: list[str],
    ) -> None:
        invoker = plugin_invoker_factory(subject)
        monkeypatch.setitem(invoker.settings_service.config_override, "_select", select)

        async with invoker.prepared(session):
            catalog_path = invoker.files["catalog"]
            catalog_path.write_text(json.dumps(DISCOVERED))
            await subject.apply_catalog_rules(invoker)
            assert "users" in catalog_path.read_text()

    @pytest.mark.asyncio
    async def test_custom_catalog_skips_validation(
        self,
        session,
        plugin_invoker_factory: Callable[[ProjectPlugin], PluginInvoker],
        subject: SingerTap,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        invoker = plugin_invoker_factory(subject)
        config_override = invoker.settings_service.config_override
        monkeypatch.setitem(config_override, "_catalog", "custom_catalog.json")
        monkeypatch.setitem(config_override, "_select", ["orders"])
        monkeypatch.setitem(config_override, "_select_filter", ["users"])

        async with invoker.prepared(session):
            invoker.files["catalog"].write_text(json.dumps(DISCOVERED))
            await subject.apply_catalog_rules(invoker)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("select_filter", (["orders"], ["orders.*"]))
    async def test_runtime_select_filter_missing_stream_nonfatal(
        self,
        session,
        plugin_invoker_factory: Callable[[ProjectPlugin], PluginInvoker],
        subject: SingerTap,
        monkeypatch: pytest.MonkeyPatch,
        select_filter: list[str],
    ) -> None:
        invoker = plugin_invoker_factory(subject)
        config_override = invoker.settings_service.config_override
        monkeypatch.setitem(config_override, "_select", ["users"])
        monkeypatch.setitem(config_override, "_select_filter", select_filter)

        async with invoker.prepared(session):
            invoker.files["catalog"].write_text(json.dumps(DISCOVERED))
            await subject.apply_catalog_rules(invoker)
