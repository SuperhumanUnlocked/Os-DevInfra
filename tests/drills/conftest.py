"""Local marker registration and temp-root isolation for the drill package."""

from __future__ import annotations

import pytest

# The lanes template, for the harness case that proves its copies (test_drill_harness).
from tests.devtools.dev_lanes_harness import lanes_template  # noqa: F401
from tests.drills.drill_harness import copy_drill_repo, mirrored_lane

# BL-138 AP-X-3-FIX (F138-06). The temp-root redirect, imported rather than
# restated. It was declared in `E3/quality/tests/conftest.py` alone, so the two
# other packages that reach the same machine-global roots -- `%TEMP%`'s
# `gepetto-node-trace`, `gepetto-t3` and `gepetto-gate-timing` -- were never
# covered. Importing the fixture functions into this conftest registers them for
# this package, the pattern the dev-lanes
# harness fixtures use in the sibling devtools package; one definition means the two copies cannot drift, which is the shape of the
# defect being closed. `real_temp_root` travels with it: without the opt-out
# fixture present, a test that needs the true root has no way to ask.
from tests.quality.conftest import (  # noqa: F401
    isolated_temp_root,
    real_temp_root,
)


@pytest.fixture(scope="session")
def lane_shape(tmp_path_factory):
    """``lane_shape(tmp_path, lane, return_branch=None)``: a fresh copy of that
    drill lane shape, built once per xdist worker (BL-178 WO-1f-D)."""
    templates = {}

    def copy(tmp_path, lane, return_branch=None):
        key = (lane, return_branch)
        if key not in templates:
            templates[key] = mirrored_lane(
                tmp_path_factory.mktemp("drill-template"), lane, return_branch=return_branch
            )
        return copy_drill_repo(templates[key], tmp_path)

    copy.templates = templates
    return copy


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``process`` marker beside the drills that carry it.

    Declared here rather than in the repo-root ``pytest.ini`` for the reason the
    devtools package declares its own: the root config is a global
    test-infrastructure surface, and every edit to it broadens the planner
    fail-closed to GLOBAL. Registration only removes the unknown-marker warning
    and gives the marker a written meaning; ``-m "not process"`` selects against
    it either way.
    """
    config.addinivalue_line(
        "markers",
        "process: drives a real shell/git subprocess matrix; minutes per module, "
        "so a substituting development Full-pytest run deselects it and the "
        "planner keeps its members on their own standard batch",
    )


@pytest.fixture(autouse=True)
def inprocess_receipt_identity(monkeypatch):
    # Fake provider results are assembled in this pytest process; real children verify their own code origin.
    from gepetto_devinfra import revisions
    from tests.process_support import inprocess_fixture_identity
    monkeypatch.setattr(revisions, 'executing_identity', inprocess_fixture_identity)
