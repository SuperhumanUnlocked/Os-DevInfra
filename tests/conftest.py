import hashlib
import os
import pytest
import tempfile
from pathlib import Path

from tests.product_reference import configure, reference

# pyproject addopts default. Only this value is redirected: an explicit --basetemp
# (lane-exec and the gates always pass an absolute one) stays untouched.
DEFAULT_BASETEMP = ".pytest-tmp"
# Host antivirus quarantines the synthetic `payloads\solo.exe` fixtures (BL-178
# WO-1e-B, ERROR_VIRUS_INFECTED) under any basetemp outside an excluded folder.
BASETEMP_ROOT_ENV = "OS_DEVINFRA_PYTEST_TEMP"


def _redirect_basetemp(config):
    root = os.environ.get(BASETEMP_ROOT_ENV, "").strip()
    if not root or config.option.basetemp != DEFAULT_BASETEMP:
        return
    if not Path(root).is_absolute():
        raise pytest.UsageError(f"{BASETEMP_ROOT_ENV} must be an absolute path, got {root!r}")
    # pytest wipes its basetemp at session start, so the shared root itself is never
    # the basetemp: one subdirectory per worktree keeps concurrent lanes apart.
    worktree = config.rootpath.resolve()
    tag = hashlib.sha256(str(worktree).lower().encode()).hexdigest()[:8]
    config.option.basetemp = str(Path(root) / f"{worktree.name}-{tag}")


TIMINGS_CURRENT = "current.xml"
TIMINGS_PREVIOUS = "previous.xml"
TIMINGS_PARTIAL = "partial.xml"
_TIMINGS_STAGE = pytest.StashKey[Path]()
_EXIT_STATUS = pytest.StashKey[int]()


def _timings_dir(config):
    worktree = config.rootpath.resolve()
    tag = hashlib.sha256(str(worktree).lower().encode()).hexdigest()[:8]
    root = os.environ.get(BASETEMP_ROOT_ENV, "").strip()
    if root and Path(root).is_absolute():
        # Beside the basetemp, never in it: pytest wipes the basetemp at session start.
        return Path(root) / f"{worktree.name}-{tag}.timings"
    if (worktree / ".gepetto-export.json").is_file():
        # A verified export must stay byte-exact (EXPORT_CONTENT_MISMATCH).
        return Path(tempfile.gettempdir()) / "gepetto-devinfra-timings" / tag
    return worktree / ".pytest_cache" / "gepetto-timings"


def whole_suite_shape(config):
    """The invocation selects the whole suite: testpaths, and no path, -k, -m,
    deselect, ignore, last-failed or stepwise narrowing, and not collect-only."""
    option = config.option
    return (
        config.args_source is pytest.Config.ArgsSource.TESTPATHS
        and not option.keyword and not option.markexpr
        and not option.deselect and not option.ignore and not option.ignore_glob
        and not getattr(option, "lf", False) and not getattr(option, "stepwise", False)
        and not option.collectonly
    )


def _persist_timings(config):
    """Default junit-xml per run, into a per-process staging file.

    Only the controller writes (xdist workers report to it); an explicit --junitxml
    and a collect-only run write nothing here. Where the file ends up is decided at
    unconfigure, once the run's outcome is known (BL-178 WO-1h-A).
    """
    if hasattr(config, "workerinput") or config.option.xmlpath or config.option.collectonly:
        return
    directory = _timings_dir(config)
    directory.mkdir(parents=True, exist_ok=True)
    stage = directory / f"running-{os.getpid()}.xml"
    config.stash[_TIMINGS_STAGE] = stage
    config.option.xmlpath = str(stage)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    session.config.stash[_EXIT_STATUS] = int(exitstatus)


def pytest_unconfigure(config):
    # junitxml has written the staging file in its sessionfinish by now.
    stage = config.stash.get(_TIMINGS_STAGE, None)
    if stage is None or not stage.is_file():
        return
    directory = stage.parent
    completed = config.stash.get(_EXIT_STATUS, None) in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED)
    # Only a complete whole-suite run may replace the basis the next run is ordered
    # by; a partial or interrupted one would leave most nodes without a timing.
    if completed and whole_suite_shape(config):
        current = directory / TIMINGS_CURRENT
        if current.is_file():
            os.replace(current, directory / TIMINGS_PREVIOUS)
        os.replace(stage, current)
    else:
        os.replace(stage, directory / TIMINGS_PARTIAL)


TIMING_ORDER_ENV = "OS_DEVINFRA_TIMING_ORDER"


def _junit_key(nodeid):
    # Mirrors _pytest.junitxml.mangle_test_address, so a node finds its own testcase.
    path, bracket, params = nodeid.partition("[")
    names = path.split("::")
    names[0] = names[0].replace("/", ".").removesuffix(".py")
    names[-1] += bracket + params
    return ".".join(names[:-1]), names[-1]


def _last_durations(config):
    # current.xml is replaced only after a complete whole-suite run ends, so the
    # controller and every xdist worker read the same file for the same order.
    from xml.etree import ElementTree
    path = _timings_dir(config) / TIMINGS_CURRENT
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        return {}
    return {(case.get("classname"), case.get("name")): float(case.get("time") or 0)
            for case in root.iter("testcase")}


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Longest tests first, by the last complete whole-suite run (BL-178 WO-1f-F).

    With `--maxschedchunk=1` this lets xdist's `load` scheduler pack the long drills
    at the front instead of leaving them as the tail. Unknown nodes follow the known
    ones in collection order; no timings file means no reorder. Collect-only output
    keeps collection order.
    """
    if config.option.collectonly or os.environ.get(TIMING_ORDER_ENV, "").strip().lower() == "off":
        return
    durations = _last_durations(config)
    if not durations:
        return
    known = {item.nodeid: durations[key] for item in items
             if (key := _junit_key(item.nodeid)) in durations}
    position = {item.nodeid: index for index, item in enumerate(items)}
    items.sort(key=lambda item: (item.nodeid not in known, -known.get(item.nodeid, 0.0),
                                 position[item.nodeid]))


def pytest_addoption(parser):
    group = parser.getgroup("product-reference")
    group.addoption("--os-product-oracle",action="store_true",default=False)
    # No defaults (BL-203): a real Product binding is always named by the caller.
    group.addoption("--product-root", default=None)
    group.addoption("--product-python", default=None)


def _require_devinfra_session_root(config):
    """A self-test session is rooted in this worktree and configured by its pyproject.

    pytest settles rootdir and config file before this conftest registers
    `--product-root`/`--product-python`, so a space-separated value
    (`--product-root D:\\Os\\Dev_Lane1`) is read as a path argument and, ahead of
    the test paths, roots the session in the Product under its `pytest.ini`.
    Every conftest here then lies outside the rootdir; pytest attaches such
    orphaned conftests to the Session, so a package's autouse fixtures reach
    every collected test -- `tests/quality`'s synthetic tool identity then plans
    a `tests/devtools` case that the real executor refuses
    (EXECUTED_EXPORT_MISMATCH) whenever both packages are collected together
    (BL-205 WO-X-7g). A Product-oracle run is rooted by its executor and keeps
    its fixtures inert, so it is not held to this.
    """
    if config.getoption("--os-product-oracle"):
        return
    root = Path(__file__).resolve().parents[1]
    inipath = config.inipath.resolve() if config.inipath else None
    if config.rootpath.resolve() != root or inipath != root / "pyproject.toml":
        raise pytest.UsageError(
            f"DEVINFRA_SESSION_ROOT_MISMATCH: rootdir {config.rootpath} with config {config.inipath} "
            f"is not this worktree {root} with its pyproject.toml; give the Product binding as "
            "--product-root=<dir> --product-python=<python>, so pytest never reads it as a test path"
        )


# tryfirst: the tmpdir plugin freezes basetemp in its own pytest_configure, and
# xdist hands each worker <that basetemp>/popen-gwN.
@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    _require_devinfra_session_root(config)
    _redirect_basetemp(config)
    _persist_timings(config)
    # Children that import a verified export would write __pycache__ into it, and
    # the export inventory then refuses (EXPORT_CONTENT_MISMATCH). Claude Code
    # shells set this ambiently, a plain operator shell does not (BL-178 WO-1f-C2);
    # xdist workers and every other child inherit it from here.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    product_root, product_python = config.getoption("--product-root"), config.getoption("--product-python")
    if any(value is not None and not value.strip() for value in (product_root, product_python)):
        raise pytest.UsageError(
            "PRODUCT_BINDING_INCOMPLETE: --product-root and --product-python must not be empty"
        )
    if (product_root is None) != (product_python is None):
        raise pytest.UsageError(
            "PRODUCT_BINDING_INCOMPLETE: --product-root and --product-python are given together; "
            "there is no default for either"
        )
    # Neither given: unbound, and every test that needs the Product skips with its reason.
    configure(product_root, product_python)
    if config.getoption('--os-product-oracle'):
        if not any(arg=='--product-root' or arg.startswith('--product-root=') for arg in config.invocation_params.args):
            raise pytest.UsageError('PRODUCT_ROOT_REQUIRED: oracle invocation must name its candidate')
        if not any(arg=='--product-python' or arg.startswith('--product-python=') for arg in config.invocation_params.args):
            raise pytest.UsageError('PRODUCT_PYTHON_REQUIRED: oracle invocation must name its interpreter')
        from os_devinfra import revisions
        from pathlib import Path
        from tests.product_reference import reference
        selected=revisions.selected_binding(reference().root)
        if Path(__file__).resolve().parents[1]!=Path(selected['export']).resolve():
            raise pytest.UsageError('ORACLE_EXPORT_MISMATCH')
        revisions.executing_identity(reference().root)


@pytest.fixture(autouse=True)
def no_configured_temp_root(request, monkeypatch):
    """BL-203 (MUST 3): no self-test resolves the operator's DevInfra temp root.

    `OS_DEVINFRA_TEMP_ROOT` outranks the system temp in
    `temp_root.resolve_temp_root`, so it is removed for every test in every
    package -- and, through the environment, for every child a test starts.
    The packages under `tests/quality`, `tests/devtools` and `tests/drills`
    additionally redirect the system temp itself (`isolated_temp_root`); the
    top-level modules keep their former system-temp behaviour. Requesting
    `real_temp_root` opts out, as it does from the redirect.
    """
    if "real_temp_root" in request.fixturenames:
        return
    from os_devinfra.quality.temp_root import TEMP_ROOT_ENV

    monkeypatch.delenv(TEMP_ROOT_ENV, raising=False)


@pytest.fixture(autouse=True)
def restored_product_root_context():
    """No test hands its Product root to the next test in its worker (BL-205 WO-X-7g).

    The execution and integration `_cli` entries publish their root as
    `OS_DEVINFRA_PRODUCT_ROOT` -- the root `revisions.executing_identity` falls
    back to, and their children inherit -- and leave it set: as a process entry
    they end with the process. Run in-process by a test, the value would outlive
    it, so the value the test started with is restored on every exit, a failed
    assertion or exception included.
    """
    name = "OS_DEVINFRA_PRODUCT_ROOT"
    before = os.environ.get(name)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = before


@pytest.fixture(scope="session")
def product_reference():
    product = reference()
    if not product.root.is_dir() or not product.python.is_file():
        pytest.fail("Explicit product root and interpreter must exist")
    return product



@pytest.fixture(scope='session', autouse=True)
def verified_tool_fixture(request):
    binary_store=None
    if request.config.getoption("--os-product-oracle",default=False):
        from os_devinfra import revisions
        from tests.product_reference import reference
        revisions.selected_binding(reference().root,binary_names=None)
        binary_store=revisions.common_directory(reference().root)/"gepetto-devinfra/bin-store"
    from tests.process_support import TOOL_ROOT, initialize_revision_fixture
    if binary_store is None and (TOOL_ROOT / '.gepetto-export.json').is_file():
        binary_store = TOOL_ROOT.parent / 'bin-store'
    # Nested stores include a 64-hex asset slot; a provider's long basetemp can
    # exceed Windows' executable-path limit before any hook is started.
    with tempfile.TemporaryDirectory(prefix='gdi-') as base:
        initialize_revision_fixture(Path(base), binary_store=binary_store)
        yield
