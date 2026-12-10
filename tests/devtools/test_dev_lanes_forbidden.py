"""Forbidden-mutation grep across the split dev-lanes controller."""

import shutil

import pytest

from tests.devtools.dev_lanes_harness import (
    _MESSAGE_LINE,
    _PWSH,
    _TOOL,
    controller_paths,
    controller_source,
)

pytestmark = [
    pytest.mark.process,
    pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"),
]


class TestForbiddenVerbs:
    """D17 replaced the blanket invariant with a per-command mutation matrix.

    `assign` pushes and `sync finalize` commits and pushes, both by design, so
    "the operator commits and pushes; the tool only prints those lines" is no
    longer true and is not asserted here. What survives unchanged is the matrix's
    absolute row: the verbs forbidden for every command, without exception.
    Containment of the publication verbs to the functions the matrix names is
    drilled beside the lifecycle commands, in
    os_organism/E3/tests/test_assign_sync_drills.py.
    """

    def test_tool_never_issues_a_forbidden_mutation(self):
        assert controller_paths(), "controller surfaces must exist"
        text = controller_source()
        code = "\n".join(
            line for line in text.split("\n")
            if not line.strip().startswith("#") and not _MESSAGE_LINE.search(line)
        )
        for verb in ("'reset'", "'--hard'", "'clean'", "'stash'", "'--force'",
                     "'--force-with-lease'", "'-D'", "'cherry-pick'", "'rebase'"):
            assert verb not in code, (
                f"dev-lanes controller must never issue git {verb}"
            )
