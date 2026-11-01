"""Local marker registration for the devtools test package."""

from __future__ import annotations

import pytest

# Fixtures for the split dev-lanes matrix live in the harness module. Declared
# here so every matrix file can request `lanes` / `shell` without importing the
# fixture functions as pytest plugins from a nested conftest.
from tests.devtools.dev_lanes_harness import (  # noqa: F401
    fingerprint_lanes,
    lanes,
    lanes_template,
    linked_lanes,
    production_lanes,
    shell,
)

# BL-138 AP-X-3-FIX (F138-06). The temp-root redirect, imported rather than
# restated. It was declared in `E3/quality/tests/conftest.py` alone, so the two
# other packages that reach the same machine-global roots -- `%TEMP%`'s
# `gepetto-node-trace`, `gepetto-t3` and `gepetto-gate-timing` -- were never
# covered. Importing the fixture functions into this conftest registers them for
# this package, the pattern the dev-lanes harness fixtures already use below;
# one definition means the two copies cannot drift, which is the shape of the
# defect being closed. `real_temp_root` travels with it: without the opt-out
# fixture present, a test that needs the true root has no way to ask.
from tests.quality.conftest import (  # noqa: F401
    isolated_temp_root,
    real_temp_root,
)


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``process`` marker beside the tests that carry it.

    Declared here rather than in the repo-root ``pytest.ini`` for the same reason
    the ``live`` marker is declared beside its own tests: the root config is a
    global test-infrastructure surface, and every edit to it broadens the planner
    fail-closed to GLOBAL. The effect is identical for anyone running this package
    -- ``-m "not process"`` selects against the marker whether or not it is
    registered; registration only removes the unknown-marker warning and gives the
    marker a written meaning.
    """
    config.addinivalue_line(
        "markers",
        "process: drives a real shell/git subprocess matrix; minutes per module, "
        "so a substituting development Full-pytest run deselects it and the "
        "planner keeps its members on their own standard batch",
    )


@pytest.fixture(autouse=True)
def inprocess_receipt_identity(monkeypatch, request):
    if request.config.getoption("--gepetto-product-oracle",default=False): return
    # Fake provider results are assembled in this pytest process; real children verify their own code origin.
    from gepetto_devinfra import revisions
    from tests.process_support import inprocess_fixture_identity
    monkeypatch.setattr(revisions, 'executing_identity', inprocess_fixture_identity)
