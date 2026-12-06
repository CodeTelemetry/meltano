"""Grader pilot overlay for meltano/meltano#3071 (PR #10461), test-only.

These assertions go through the `meltano run` CLI only, so the same file runs
unchanged on the pre-PR baseline (where `--select` does not exist and every
test is expected to fail) and on the PR head.
"""

from __future__ import annotations

import typing as t
from unittest import mock

import pytest

from meltano.cli import cli

if t.TYPE_CHECKING:
    from fixtures.cli import MeltanoCliRunner
    from meltano.core.plugin.project_plugin import ProjectPlugin


def _invoke(
    cli_runner: MeltanoCliRunner,
    args: list[str],
) -> tuple[t.Any, dict[str, list[t.Any]]]:
    """Run `meltano run --dry-run ...` and collect each extractor's filter.

    Returns:
        The click result and, for each extract-load block set in run order,
        the extractor name mapped to the `_select_filter` it would run with.
    """
    with mock.patch(
        "meltano.cli.run._run_blocks",
        new_callable=mock.AsyncMock,
    ) as rb:
        result = cli_runner.invoke(cli, ["run", "--dry-run", "--no-install", *args])

    filters: dict[str, list[t.Any]] = {}
    if rb.await_count:
        for elb in rb.await_args.args[2]:
            extractor = elb.blocks[0]
            filters.setdefault(extractor.context.plugin.name, []).append(
                extractor.context.settings_service.get("_select_filter"),
            )
    return result, filters


@pytest.mark.backend("sqlite")
@pytest.mark.usefixtures("project")
class TestRunSelectScope:
    def test_selector_applies_only_to_named_extractor_in_multi_block_run(
        self,
        cli_runner: MeltanoCliRunner,
        tap: ProjectPlugin,
        inherited_tap: ProjectPlugin,
        target: ProjectPlugin,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TAP_MOCK_INHERITED__SELECT_FILTER", '["configured"]')
        result, filters = _invoke(
            cli_runner,
            [
                "--select",
                f"{tap.name}:tags",
                "--exclude",
                f"{tap.name}:tags.x",
                "-s",
                f"{tap.name}:commits",
                tap.name,
                target.name,
                inherited_tap.name,
                target.name,
            ],
        )
        assert result.exit_code == 0, result.output
        # Repeated --select/--exclude combine: selections in order, then
        # exclusions, as `meltano el` builds the filter.
        assert filters[tap.name] == [["tags", "commits", "!tags.x"]]
        # The extractor that was not named keeps its configured filter.
        assert filters[inherited_tap.name] == [["configured"]]

    def test_selectors_for_two_extractors_stay_separate(
        self,
        cli_runner: MeltanoCliRunner,
        tap: ProjectPlugin,
        inherited_tap: ProjectPlugin,
        target: ProjectPlugin,
    ) -> None:
        result, filters = _invoke(
            cli_runner,
            [
                "--exclude",
                f"{inherited_tap.name}:Account",
                "--select",
                f"{tap.name}:tags",
                "--select",
                f"{inherited_tap.name}:Lead",
                tap.name,
                target.name,
                inherited_tap.name,
                target.name,
            ],
        )
        assert result.exit_code == 0, result.output
        assert filters[tap.name] == [["tags"]]
        assert filters[inherited_tap.name] == [["Lead", "!Account"]]

    def test_unnamed_parent_extractor_is_unchanged(
        self,
        cli_runner: MeltanoCliRunner,
        tap: ProjectPlugin,
        inherited_tap: ProjectPlugin,
        target: ProjectPlugin,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("TAP_MOCK__SELECT_FILTER", '["parent-configured"]')
        result, filters = _invoke(
            cli_runner,
            [
                "--exclude",
                f"{inherited_tap.name}:Account",
                tap.name,
                target.name,
                inherited_tap.name,
                target.name,
            ],
        )
        assert result.exit_code == 0, result.output
        assert filters[tap.name] == [["parent-configured"]]
        assert filters[inherited_tap.name] == [["!Account"]]

    @pytest.mark.parametrize(
        "named",
        ("loader", "extractor-not-in-run", "unknown"),
    )
    def test_invalid_target_gives_actionable_error(
        self,
        cli_runner: MeltanoCliRunner,
        tap: ProjectPlugin,
        inherited_tap: ProjectPlugin,
        target: ProjectPlugin,
        named: str,
    ) -> None:
        name = {
            "loader": target.name,
            "extractor-not-in-run": inherited_tap.name,
            "unknown": "tap-does-not-exist",
        }[named]
        result, filters = _invoke(
            cli_runner,
            ["--select", f"{name}:tags", tap.name, target.name],
        )
        assert result.exit_code == 1
        # Nothing ran, and the message names the plugin and says what is wrong.
        assert filters == {}
        assert f"'{name}'" in result.stderr
        assert "not an extractor in this run" in result.stderr
