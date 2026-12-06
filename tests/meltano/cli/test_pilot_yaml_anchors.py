"""Grader pilot test-only overlay for meltano/meltano#7206 (PR #10421).

Not part of the upstream PR. The same file is run unchanged on the baseline
(6c58634959a5) and on the candidate (8fb933cd28f4). Merge keys (`<<`) are out of
scope for the PR and are not asserted here.
"""

from __future__ import annotations

import io
import re
from textwrap import dedent

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from asserts import assert_cli_runner
from meltano.cli import cli
from meltano.core.behavior.canonical import Canonical
from meltano.core.yaml import yaml

MELTANO_YML = """\
plugins:
  extractors:
  - name: tap-pilot-anchors
    namespace: tap_pilot_anchors
    executable: tap-pilot-anchors
    pip_url: tap-pilot-anchors
    settings:
    - name: unrelated
    - name: other_unrelated
    config:
      stream_maps:
        first: &values
          a: '"x"'
          b: '"y"'
        second: *values
        third:
          a: '"x"'
          b: '"y"'
      lists: &items
      - one
      - two
      more: *items
      plain_list:
      - one
      - two
"""


def _markers(text: str) -> list[str]:
    return sorted(re.findall(r"[&*][A-Za-z_][A-Za-z0-9_]*", text))


def _resolved(text: str) -> dict:
    return YAML(typ="safe", pure=True).load(text)


def _config(doc: dict) -> dict:
    return doc["plugins"]["extractors"][0]["config"]


class TestPilotYamlAnchorsConfigSet:
    def test_config_set_unrelated_setting_keeps_anchors(
        self,
        cli_runner,
        project,
    ) -> None:
        original = project.meltanofile.read_text()
        project.meltanofile.write_text(MELTANO_YML)
        project.refresh()
        try:
            result = cli_runner.invoke(
                cli,
                ["config", "set", "tap-pilot-anchors", "unrelated", "value"],
            )
            assert_cli_runner(result)
            after_first = project.meltanofile.read_text()

            # A second write must keep them too.
            project.refresh()
            result = cli_runner.invoke(
                cli,
                ["config", "set", "tap-pilot-anchors", "other_unrelated", "v2"],
            )
            assert_cli_runner(result)
            after_second = project.meltanofile.read_text()
        finally:
            project.meltanofile.write_text(original)
            project.refresh()

        expected_markers = ["&items", "&values", "*items", "*values"]
        for contents in (after_first, after_second):
            # Anchors and aliases survive, and no new anchors/aliases appear
            # (the unanchored `third` mapping and `plain_list` stay expanded).
            assert _markers(contents) == expected_markers, contents
            assert "first: &values" in contents
            assert "second: *values" in contents
            assert "lists: &items" in contents
            assert "more: *items" in contents
            assert "&id" not in contents

        # Values stay semantically identical, apart from the new settings.
        before = _resolved(MELTANO_YML)
        after = _resolved(after_second)
        added = _config(after)
        assert added.pop("unrelated") == "value"
        assert added.pop("other_unrelated") == "v2"
        # Meltano writes a generated `project_id` when the file has none.
        after.pop("project_id", None)
        assert after == before


class TestPilotYamlAnchorsCanonical:
    def test_nested_anchor_and_alias_in_list_round_trip(self) -> None:
        contents = dedent(
            """\
            outer: &outer
              inner: &inner
                k: v
              ref: *inner
            uses:
            - *outer
            - *inner
            """,
        )
        mapping = yaml.load(io.StringIO(contents))
        obj = Canonical.parse(mapping).canonical()

        out = io.StringIO()
        yaml.dump(obj, out)
        assert out.getvalue() == contents
        assert _resolved(out.getvalue()) == _resolved(contents)

    def test_unanchored_shared_commented_map_gains_no_alias(self) -> None:
        shared = CommentedMap([("a", 1)])
        obj = Canonical(first=shared, second=shared).canonical()

        out = io.StringIO()
        yaml.dump(obj, out)
        assert _markers(out.getvalue()) == []
        assert out.getvalue() == "first:\n  a: 1\nsecond:\n  a: 1\n"
