"""Grader pilot test-only overlay for meltano/meltano#3297 (PR #10112).

Applies identical assertions to the baseline (711f2f974) and the candidate
(d81f2469e): environment selection semantics and the exact log records emitted
while selecting and activating the Meltano environment.
"""

from __future__ import annotations

import logging
import typing as t
from unittest import mock

import pytest

from meltano.cli.cli import detect_selected_environment
from meltano.core.project import PROJECT_ENVIRONMENT_ENV, Project
from meltano.core.project_settings_service import ProjectSettingsService
from meltano.core.utils import NotFound

if t.TYPE_CHECKING:
    from collections.abc import Iterator

NO_ENV_MSG = "No Meltano environment was selected"
NULL_DEFAULT_MSG = (
    "The `default_environment` setting in `meltano.yml` is explicitly set "
    "to null. To use no default environment, remove the `default_environment` "
    "key from `meltano.yml`."
)
LOGGERS = ("meltano.cli.cli", "meltano.core.project")


def _records(caplog: pytest.LogCaptureFixture) -> list[tuple[str, int, str]]:
    # structlog's stdlib logger stores the event dict as the record's msg.
    return [
        (
            r.name,
            r.levelno,
            r.msg["event"] if isinstance(r.msg, dict) else r.getMessage(),
        )
        for r in caplog.records
        if r.name in LOGGERS
    ]


def _meltano_yml(config: dict[str, t.Any]) -> t.Any:
    return mock.patch.object(
        ProjectSettingsService,
        "flat_meltano_yml_config",
        new_callable=lambda: property(lambda _: config),
    )


@pytest.fixture
def no_env_sources(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(PROJECT_ENVIRONMENT_ENV, raising=False)
    with mock.patch(
        "meltano.core.project.Project.dotenv_env",
        new_callable=mock.PropertyMock,
        return_value={},
    ):
        yield


@pytest.fixture
def capture(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    with (
        caplog.at_level(logging.DEBUG, logger="meltano.cli.cli"),
        caplog.at_level(logging.DEBUG, logger="meltano.core.project"),
    ):
        yield caplog


@pytest.mark.usefixtures("no_env_sources")
class TestActiveEnvLog:
    def test_active_env_log_explicit_cli(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        result = detect_selected_environment(
            cli_environment="staging",
            cli_no_environment=False,
            project=project,
        )
        assert result == ("staging", False)
        assert _records(capture) == []

    def test_active_env_log_env_var(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv(PROJECT_ENVIRONMENT_ENV, "prod")
        result = detect_selected_environment(
            cli_environment=None,
            cli_no_environment=False,
            project=project,
        )
        assert result == ("prod", False)
        assert _records(capture) == []

    def test_active_env_log_default_from_meltano_yml(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        result = detect_selected_environment(
            cli_environment=None,
            cli_no_environment=False,
            project=project,
        )
        assert result == ("dev", True)
        assert _records(capture) == []

    def test_active_env_log_no_environment_flag_logged_once(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        result = detect_selected_environment(
            cli_environment="dev",
            cli_no_environment=True,
            project=project,
        )
        assert result == (None, False)
        assert _records(capture) == [("meltano.cli.cli", logging.INFO, NO_ENV_MSG)]

    def test_active_env_log_null_string_logged_once(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        result = detect_selected_environment(
            cli_environment="NULL",
            cli_no_environment=False,
            project=project,
        )
        assert result == (None, False)
        assert _records(capture) == [("meltano.cli.cli", logging.INFO, NO_ENV_MSG)]

    def test_active_env_log_null_default_warns(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        with _meltano_yml({"default_environment": None}):
            result = detect_selected_environment(
                cli_environment=None,
                cli_no_environment=False,
                project=project,
            )
        assert result == (None, False)
        assert _records(capture) == [
            ("meltano.cli.cli", logging.WARNING, NULL_DEFAULT_MSG),
            ("meltano.cli.cli", logging.INFO, NO_ENV_MSG),
        ]

    def test_active_env_log_unset_default(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        with _meltano_yml({}):
            result = detect_selected_environment(
                cli_environment=None,
                cli_no_environment=False,
                project=project,
            )
        assert result == (None, False)
        assert _records(capture) == [("meltano.cli.cli", logging.INFO, NO_ENV_MSG)]

    def test_active_env_log_activation_named(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        previous = project.environment
        try:
            project.activate_environment("staging")
            assert project.environment is not None
            assert project.environment.name == "staging"
        finally:
            project.refresh(environment=previous)
        assert _records(capture) == [
            ("meltano.core.project", logging.INFO, "Environment 'staging' is active"),
        ]

    def test_active_env_log_missing_named(
        self,
        project: Project,
        capture: pytest.LogCaptureFixture,
    ) -> None:
        previous = project.environment
        try:
            with pytest.raises(NotFound, match=r"Environment 'nope' was not found\."):
                project.activate_environment("nope")
            assert project.environment is previous
        finally:
            project.refresh(environment=previous)
        assert _records(capture) == []
