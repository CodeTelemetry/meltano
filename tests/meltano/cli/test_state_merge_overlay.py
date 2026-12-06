"""Pilot test-only overlay for ordered multi-source ``meltano state merge``.

Not part of upstream PR #10460. The same assertions run on the pre-PR
baseline and on the PR head, against two temporary local state stores: the
SQLite system database and a ``file://`` state backend under ``tmp_path``.
"""

from __future__ import annotations

import json
import typing as t
from unittest import mock

import pytest

from asserts import assert_cli_runner
from meltano.cli import cli
from meltano.core.state_service import StateService

if t.TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from sqlalchemy.orm import Session

    from fixtures.cli import MeltanoCliRunner
    from meltano.core.project import Project

SRC_A = {
    "singer_state": {
        "bookmarks": {
            "orders": {
                "replication_key": "updated_at",
                "replication_key_value": "2024-01-01",
            },
            "users": {"replication_key_value": "a"},
        },
    },
}
SRC_B = {
    "singer_state": {
        "bookmarks": {
            "orders": {"replication_key_value": "2024-06-01"},
            "items": {"replication_key_value": "b"},
        },
    },
}
DST = {
    "singer_state": {
        "bookmarks": {
            "orders": {"replication_key_value": "2023-01-01", "extra": "dst"},
            "dst_only": {"replication_key_value": "d"},
        },
    },
}


def _expected(orders_value: str, *, with_a: bool, with_b: bool) -> dict:
    orders: dict[str, str] = {"replication_key_value": orders_value, "extra": "dst"}
    bookmarks: dict[str, dict[str, str]] = {
        "orders": orders,
        "dst_only": {"replication_key_value": "d"},
    }
    if with_a:
        orders["replication_key"] = "updated_at"
        bookmarks["users"] = {"replication_key_value": "a"}
    if with_b:
        bookmarks["items"] = {"replication_key_value": "b"}
    return {"singer_state": {"bookmarks": bookmarks}}


@pytest.fixture(params=("systemdb", "filesystem"))
def overlay_service(
    request: pytest.FixtureRequest,
    project: Project,
    job_history_session: Session,
    tmp_path: Path,
) -> Iterator[StateService]:
    if request.param == "systemdb":
        yield StateService(project, session=job_history_session)
        return
    state_dir = tmp_path / "state"
    project.settings.set(["state_backend", "uri"], f"file://{state_dir}")
    try:
        # add_state also records a job row in the session for any backend.
        service = StateService(project, session=job_history_session)
        assert service.state_store_manager.label.startswith("Local")
        yield service
    finally:
        project.settings.unset(["state_backend", "uri"])


def _seed(service: StateService, *targets: str) -> None:
    service.set_state("src-a", json.dumps(SRC_A))
    service.set_state("src-b", json.dumps(SRC_B))
    for target in targets:
        service.set_state(target, json.dumps(DST))


def _merge(
    cli_runner: MeltanoCliRunner,
    service: StateService,
    target: str,
    *sources: str,
) -> None:
    args = ["state", "merge"]
    for source in sources:
        args += ["--from-state-id", source]
    with mock.patch("meltano.cli.state.StateService", return_value=service):
        result = cli_runner.invoke(cli, [*args, target])
    assert_cli_runner(result)


class TestStateMergeOverlay:
    def test_overlay_one_source_control(
        self,
        overlay_service: StateService,
        cli_runner: MeltanoCliRunner,
    ) -> None:
        _seed(overlay_service, "dst")
        _merge(cli_runner, overlay_service, "dst", "src-b")
        assert overlay_service.get_state("dst") == _expected(
            "2024-06-01",
            with_a=False,
            with_b=True,
        )

    @pytest.mark.parametrize(
        ("order", "winner"),
        (
            pytest.param(("src-a", "src-b"), "2024-06-01", id="b-last"),
            pytest.param(("src-b", "src-a"), "2024-01-01", id="a-last"),
        ),
    )
    def test_overlay_repeated_legacy_merges(
        self,
        overlay_service: StateService,
        cli_runner: MeltanoCliRunner,
        order: tuple[str, str],
        winner: str,
    ) -> None:
        _seed(overlay_service, "dst")
        for source in order:
            _merge(cli_runner, overlay_service, "dst", source)
        assert overlay_service.get_state("dst") == _expected(
            winner,
            with_a=True,
            with_b=True,
        )

    @pytest.mark.parametrize(
        ("order", "winner"),
        (
            pytest.param(("src-a", "src-b"), "2024-06-01", id="b-last"),
            pytest.param(("src-b", "src-a"), "2024-01-01", id="a-last"),
        ),
    )
    def test_overlay_two_sources_one_command(
        self,
        overlay_service: StateService,
        cli_runner: MeltanoCliRunner,
        order: tuple[str, str],
        winner: str,
    ) -> None:
        _seed(overlay_service, "dst")
        _merge(cli_runner, overlay_service, "dst", *order)
        assert overlay_service.get_state("dst") == _expected(
            winner,
            with_a=True,
            with_b=True,
        )

    @pytest.mark.parametrize(
        "order",
        (
            pytest.param(("src-a", "src-b"), id="b-last"),
            pytest.param(("src-b", "src-a"), id="a-last"),
        ),
    )
    def test_overlay_one_command_equals_repeated_legacy(
        self,
        overlay_service: StateService,
        cli_runner: MeltanoCliRunner,
        order: tuple[str, str],
    ) -> None:
        _seed(overlay_service, "dst-legacy", "dst-multi")
        for source in order:
            _merge(cli_runner, overlay_service, "dst-legacy", source)
        _merge(cli_runner, overlay_service, "dst-multi", *order)
        assert overlay_service.get_state("dst-multi") == overlay_service.get_state(
            "dst-legacy",
        )
