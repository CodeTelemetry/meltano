"""Grader-pilot test-only overlay for meltano/meltano#8245 (PR #10458).

Behavioural assertions applied identically to the baseline (391335243) and
the candidate (412a34e6f). Not part of the upstream PR. Each class gets its own
disposable project from the class-scoped `project` fixture.
"""

from __future__ import annotations

import typing as t
import warnings

from asserts import assert_cli_runner
from meltano.cli import cli
from meltano.core import yaml

if t.TYPE_CHECKING:
    from fixtures.cli import MeltanoCliRunner
    from meltano.core.plugin.project_plugin import ProjectPlugin
    from meltano.core.project import Project


def _meltano_yml(project: Project) -> dict[str, t.Any]:
    return dict(yaml.load(project.meltanofile))


def _effective(project: Project, name: str) -> t.Any:
    project.refresh()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return project.settings.get(name)


def _tap_entry(conf: dict[str, t.Any], name: str) -> dict[str, t.Any]:
    (entry,) = (p for p in conf["plugins"]["extractors"] if p["name"] == name)
    return dict(entry)


class TestCliObjectSetting:
    def test_cli_object_nests_log_level(
        self,
        cli_runner: MeltanoCliRunner,
        project: Project,
        tap: ProjectPlugin,
    ) -> None:
        # Unrelated plugin setting that must stay untouched.
        res = cli_runner.invoke(cli, ["config", "set", tap.name, "test", "keep-me"])
        assert_cli_runner(res)
        tap_before = _tap_entry(_meltano_yml(project), tap.name)
        assert dict(tap_before["config"])["test"] == "keep-me"

        # Ignore "Unknown setting" warnings so that the pre-fix baseline shows
        # what it persists instead of failing on pytest's warnings-as-errors.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            res = cli_runner.invoke(
                cli,
                ["config", "set", "meltano", "cli", '{"log_level": "debug"}'],
            )
        assert_cli_runner(res)

        after = _meltano_yml(project)
        # Persisted as a nested mapping, not a JSON string under `cli`.
        assert isinstance(after.get("cli"), dict), (res.stdout, repr(after))
        assert dict(after["cli"]) == {"log_level": "debug"}
        assert "cli.log_level" not in after
        # Effective dotted setting resolves through the nested object.
        assert _effective(project, "cli.log_level") == "debug"
        # Unrelated plugin configuration is unchanged.
        assert _tap_entry(after, tap.name) == tap_before

        res = cli_runner.invoke(cli, ["config", "unset", "meltano", "cli"])
        assert_cli_runner(res)
        assert "cli" not in _meltano_yml(project)


class TestCliLogLevelScalarControl:
    def test_cli_log_level_scalar_control(
        self,
        cli_runner: MeltanoCliRunner,
        project: Project,
    ) -> None:
        # Control: the existing scalar dotted setting keeps working.
        res = cli_runner.invoke(
            cli,
            [
                "config",
                "set",
                "--store=meltano_yml",
                "meltano",
                "cli.log_level",
                "warning",
            ],
        )
        assert_cli_runner(res)
        persisted = _meltano_yml(project)
        assert "cli" in persisted, (res.stdout, repr(persisted))
        assert dict(persisted["cli"]) == {"log_level": "warning"}
        assert _effective(project, "cli.log_level") == "warning"

        res = cli_runner.invoke(
            cli,
            ["config", "unset", "--store=meltano_yml", "meltano", "cli.log_level"],
        )
        assert_cli_runner(res)
        assert "cli" not in _meltano_yml(project)
