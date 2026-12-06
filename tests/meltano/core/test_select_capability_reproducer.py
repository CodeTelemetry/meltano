"""Grader-pilot reproducer for meltano/meltano#6717 (PR #10430).

Uses only APIs that exist both before and after the PR, so the same assertions
run unchanged on the PR's parent commit and on the PR head. Test-only overlay.
"""

from __future__ import annotations

import typing as t
from unittest import mock

import pytest

from meltano.core.error import MeltanoError
from meltano.core.select_service import SelectService

if t.TYPE_CHECKING:
    from sqlalchemy.orm.session import Session

    from meltano.core.project import Project


@pytest.fixture
def mock_loggers(monkeypatch: pytest.MonkeyPatch) -> tuple[mock.Mock, mock.Mock]:
    tap_logger = mock.Mock()
    select_logger = mock.Mock()
    monkeypatch.setattr("meltano.core.plugin.singer.tap.logger", tap_logger)
    # The select service has no module logger before the fix
    monkeypatch.setattr(
        "meltano.core.select_service.logger",
        select_logger,
        raising=False,
    )
    return tap_logger, select_logger


def _warnings(logger: mock.Mock) -> list[str]:
    return [str(call.args[0]) for call in logger.warning.call_args_list]


@pytest.mark.usefixtures("tap")
def test_repro_add_pattern_without_catalog_capability_fails(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SelectService(project, "tap-mock")
    monkeypatch.setattr(service.extractor, "capabilities", ["discover", "state"])
    try:
        with pytest.raises(MeltanoError, match="capability"):
            service.update("users", "*", exclude=False)
        assert service.current_select == ["*.*"]
    finally:
        service.clear()


@pytest.mark.asyncio
@pytest.mark.usefixtures("tap")
async def test_repro_list_without_catalog_capability_fails(
    project: Project,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SelectService(project, "tap-mock")
    monkeypatch.setattr(service.extractor, "capabilities", ["discover", "state"])
    invoker = mock.Mock(side_effect=AssertionError("tap must not be invoked"))
    monkeypatch.setattr("meltano.core.select_service.invoker_factory", invoker)
    with pytest.raises(MeltanoError, match="capability"):
        await service.list_all(session)


@pytest.mark.usefixtures("tap")
def test_repro_remove_and_clear_work_without_catalog_capability(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SelectService(project, "tap-mock")
    service.update("users", "*", exclude=False)
    service.update("posts", "id", exclude=False)
    monkeypatch.setattr(service.extractor, "capabilities", ["discover"])
    try:
        service.update("users", "*", exclude=False, remove=True)
        assert service.current_select == ["posts.id"]
    finally:
        service.clear()
    assert service.current_select == ["*.*"]


@pytest.mark.parametrize("capability", ("catalog", "properties"))
@pytest.mark.usefixtures("tap")
def test_repro_either_capability_allows_selection(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
    capability: str,
) -> None:
    service = SelectService(project, "tap-mock")
    monkeypatch.setattr(service.extractor, "capabilities", [capability, "discover"])
    try:
        service.update("posts", "*", exclude=False)
        assert service.current_select == ["posts.*"]
    finally:
        service.clear()


@pytest.mark.usefixtures("tap")
def test_repro_select_warns_when_catalog_extra_set(
    project: Project,
    mock_loggers: tuple[mock.Mock, mock.Mock],
) -> None:
    _, select_logger = mock_loggers
    service = SelectService(project, "tap-mock")
    plugin = service.extractor
    plugin.extras["catalog"] = "custom_catalog.json"
    project.plugins.update_plugin(plugin)
    try:
        service.update("users", "*", exclude=False)
        warnings = _warnings(select_logger)
        assert len(warnings) == 1
        assert "ignored" in warnings[0]
        assert "custom_catalog.json" in warnings[0]
    finally:
        service.clear()
        plugin = SelectService(project, "tap-mock").extractor
        del plugin.extras["catalog"]
        project.plugins.update_plugin(plugin)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("extras", "expected"),
    (
        pytest.param({"_select": ["users.*"]}, "`select`", id="select"),
        pytest.param({"_metadata": {"users": {"k": "v"}}}, "`metadata`", id="metadata"),
        pytest.param(
            {"_schema": {"users": {"id": {"type": "string"}}}}, "`schema`", id="schema"
        ),
        pytest.param({}, None, id="defaults"),
    ),
)
async def test_repro_apply_catalog_rules_warns_on_override(
    session: Session,
    tap,
    plugin_invoker_factory,
    mock_loggers: tuple[mock.Mock, mock.Mock],
    monkeypatch: pytest.MonkeyPatch,
    extras: dict[str, t.Any],
    expected: str | None,
) -> None:
    tap_logger, _ = mock_loggers
    invoker = plugin_invoker_factory(tap)
    override = invoker.settings_service.config_override
    defaults = {"_select": ["*.*"], "_metadata": {}, "_schema": {}}
    monkeypatch.setitem(override, "_catalog", "custom_catalog.json")
    for name, default in defaults.items():
        monkeypatch.setitem(override, name, extras.get(name, default))

    async with invoker.prepared(session):
        # Applying rules must keep working (the catalog file just isn't there)
        await tap.apply_catalog_rules(invoker)

    warnings = [w for w in _warnings(tap_logger) if "ignored" in w]
    if expected is None:
        assert warnings == []
    else:
        assert len(warnings) == 1
        assert expected in warnings[0]
        assert "custom_catalog.json" in warnings[0]
