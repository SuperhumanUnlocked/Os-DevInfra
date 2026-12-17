"""Per-test isolation of the system temp root.

THE DEFECT THIS CLOSES (BL-138 AP-6 WO-2b, measured in WO-2).
`member_coverage.node_trace_path` derives a MACHINE-GLOBAL path from the plan
digest and the batch token alone:

    <tempfile.gettempdir()>/gepetto-node-trace/<plan digest[-16:]>-<token>.nodeids

Two tests that build the same plan therefore address the same file, and
`prepare_node_trace` UNLINKS it before every invocation. Run serially they take
turns and nothing shows; run under `-n auto` they are on different workers at
the same moment, and one deletes the trace the other is about to be judged on.
Measured at `befbe186` with the AP-6 edits removed: `os_organism/E3/quality -n auto`
failed 3 of 4 runs, each on a *different* test, while serial was clean. 1,921
stale traces had accumulated in that root; nothing ever cleans it.

It is a TEST-ISOLATION defect and not a production one -- a real T1/T2 gate runs
one batch per plan per lane, and a T3 path names its run (BL-206 AP-A3: two runs
of one plan would otherwise collide in the machine-global `lane-integration`
subtree) -- which is why the fix is here.

WHY THE TEMP ROOT AND NOT THE TRACE FUNCTION. Patching
`member_coverage.node_trace_path` would fix the trace and leave its siblings:
`integration.py` derives its T3 basetemp under `<gettempdir()>/gepetto-t3` from
the same plan digest, and `gate_timing` puts its store under
`<gettempdir()>/gepetto-gate-timing`. All three are the same FI-1 class -- a
test writing to a shared location outside its `tmp_path` -- and all three follow
`tempfile.gettempdir()`, which is read at call time. Redirecting the root closes
the class in one place instead of chasing each derivation as it is added.

BL-203. All three now derive from `temp_root.resolve_temp_root()`, whose rule
ranks `OS_DEVINFRA_TEMP_ROOT` ABOVE `tempfile.gettempdir()`. An operator
who sets the variable would therefore pull every self-test back onto the real
configured root, its timing store and its node traces. The redirect removes the
variable for the test and for every child it spawns, so resolution falls through
to the redirected system temp -- the one rule, exercised as it is, with nothing
in production patched.
"""

from __future__ import annotations

import tempfile

import pytest


@pytest.fixture
def real_temp_root() -> str:
    """The unredirected DevInfra temp root; requesting it disables the redirect.

    For a test whose subject IS the absolute location -- "the store is outside
    every worktree", say -- where asserting against a redirected root would
    prove only that the fixture ran. Resolved by the production rule
    (`OS_DEVINFRA_TEMP_ROOT`, else the system temp), so it names what a
    real gate would use. A test taking it computes paths there; it must not
    write there.
    """
    from os_devinfra.quality.temp_root import resolve_temp_root

    return str(resolve_temp_root())


#: The environment variables `tempfile.gettempdir()` consults in a FRESH
#: process, in its own order. A child does not inherit `tempfile.tempdir` --
#: that is an in-process global -- so a test that spawns one needs these too.
_TEMPDIR_VARIABLES = ("TMPDIR", "TEMP", "TMP")


@pytest.fixture(autouse=True)
def isolated_temp_root(request, tmp_path_factory, monkeypatch):
    """Point `tempfile.gettempdir()` at a directory of this test's own.

    Autouse and opt-out rather than opt-in: the collision is between tests that
    never reference each other, so any module left out reintroduces it for every
    module that opted in. `tempfile.tempdir` is the documented override and is
    consulted on every `gettempdir()` call, so every derivation follows without
    a single production import being patched. `monkeypatch` restores it.

    BL-138 AP-X-3-FIX (F138-06) adds the environment half. Patching
    `tempfile.tempdir` alone redirects this interpreter and nothing it spawns:
    measured, `E3/devtools/tests/test_lane_exec.py` drove three real gate
    batches per run whose CHILDREN resolved the true `%TEMP%`, writing six node
    traces and six rows into the operator's gate-timing store on every run. The
    store keeps a window of three per basis, and one of those bases is shared
    with real elevated gate runs -- so a mocked 0.0027 s batch sat in the same
    three-row window as two genuine 7 s ones, displacing a real measurement.
    Setting the variables the child reads closes that half. The wrapper's
    basetemps are rooted at its explicit `-BasetempRoot`, which every wrapper
    case passes, so nothing that asserts on those moves.

    BL-203 (MUST 3): `OS_DEVINFRA_TEMP_ROOT` outranks the system temp in
    `temp_root.resolve_temp_root`, so it is REMOVED here, in this process and
    -- through the environment -- in every child. `OS_DEVINFRA_PYTEST_TEMP`
    is untouched: it only places the session basetemp this root is cut from.
    """
    if "real_temp_root" in request.fixturenames:
        return None
    # From the factory, not from `tmp_path`: a test's own `tmp_path` is
    # something tests look INSIDE -- `test_drill_harness.py` asserts the exact
    # entry list of the directory its fixtures built there -- and a redirect
    # that leaves a `systemp/` in it fails those for a reason that has nothing
    # to do with what they check. The factory hands out a sibling under the
    # session basetemp instead, so the redirect is invisible to every test that
    # is not asking for it.
    from os_devinfra.quality.temp_root import TEMP_ROOT_ENV

    root = tmp_path_factory.mktemp("systemp")
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    monkeypatch.delenv(TEMP_ROOT_ENV, raising=False)
    for variable in _TEMPDIR_VARIABLES:
        monkeypatch.setenv(variable, str(root))
    return root


@pytest.fixture
def real_state_roots() -> None:
    """Requesting it lets the session state bracket discover real data dirs."""
    return None


@pytest.fixture(autouse=True)
def isolated_state_roots(request, monkeypatch):
    """Keep the executor's state bracket (BL-147 AP-3) off real lanes' live data.

    The synthetic plans here run `execute_plan_batch` with a `lane_root` that is
    a real lane path on the development host (see `test_quality_execution.py`),
    so the bracket would snapshot another lane's
    live `os_organism/**/data` and a concurrent gate there could flip a unit test.
    Discovery answers "none" instead; the temp-root half already follows the
    `isolated_temp_root` redirect above. Opt out with `real_state_roots`.
    """
    if request.config.getoption("--os-product-oracle",default=False): return
    if "real_state_roots" in request.fixturenames:
        return
    from os_devinfra.quality import execution

    monkeypatch.setattr(execution, "state_data_directories", lambda lane_root: ())


@pytest.fixture(autouse=True)
def synthetic_tool_identity(monkeypatch, request):
    if request.config.getoption("--os-product-oracle",default=False): return
    from os_devinfra.quality import contracts, execution
    identity = lambda product_root=None: ('1' * 40, 'sha256:' + '2' * 64)
    monkeypatch.setattr(contracts, 'executed_tool_identity', identity)
    monkeypatch.setattr(execution, 'executed_tool_identity', identity)


@pytest.fixture(autouse=True)
def attempt_job_only_in_children(monkeypatch, request):
    """BL-206 AP-A3 (WO-206-A3b5 MUST 6). The T3 `execute` puts its own process
    into a kill-on-close attempt job. In-process CLI tests call it in the pytest
    worker, which would then end every process the worker starts later, its
    own xdist peers' fixtures included. Here it is recorded instead (the list
    is the fixture's value); the real job is set up only in the isolated child
    processes of the tests that prove it, and no test leaves a worker in it."""
    if request.config.getoption("--os-product-oracle", default=False):
        yield None
        return
    from os_devinfra.quality import integration, t3_cleanup

    calls: list[str] = []
    monkeypatch.setattr(integration, "contain_attempt", lambda: calls.append("contain_attempt"))
    yield calls
    assert not t3_cleanup._CONTAINED, "a pytest worker was put into the T3 attempt job"
