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
BASETEMP_ROOT_ENV = "GEPETTO_DEVINFRA_PYTEST_TEMP"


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


def _persist_timings(config):
    """Default junit-xml per run, keeping this run as current and the last as previous.

    Only the controller rotates and writes (xdist workers report to it); an explicit
    --junitxml and a collect-only run leave the kept pair untouched.
    """
    if hasattr(config, "workerinput") or config.option.xmlpath or config.option.collectonly:
        return
    directory = _timings_dir(config)
    directory.mkdir(parents=True, exist_ok=True)
    current = directory / TIMINGS_CURRENT
    if current.is_file():
        os.replace(current, directory / TIMINGS_PREVIOUS)
    config.option.xmlpath = str(current)


def pytest_addoption(parser):
    group = parser.getgroup("product-reference")
    group.addoption("--gepetto-product-oracle",action="store_true",default=False)
    group.addoption("--product-root", default=r"D:\Gepetto_Os")
    group.addoption("--product-python", default=r"D:\Gepetto_Os\.venv\Scripts\python.exe")


# tryfirst: the tmpdir plugin freezes basetemp in its own pytest_configure, and
# xdist hands each worker <that basetemp>/popen-gwN.
@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    _redirect_basetemp(config)
    _persist_timings(config)
    # Children that import a verified export would write __pycache__ into it, and
    # the export inventory then refuses (EXPORT_CONTENT_MISMATCH). Claude Code
    # shells set this ambiently, a plain operator shell does not (BL-178 WO-1f-C2);
    # xdist workers and every other child inherit it from here.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    configure(config.getoption("--product-root"), config.getoption("--product-python"))
    if config.getoption('--gepetto-product-oracle'):
        if not any(arg=='--product-root' or arg.startswith('--product-root=') for arg in config.invocation_params.args):
            raise pytest.UsageError('PRODUCT_ROOT_REQUIRED: oracle invocation must name its candidate')
        if not any(arg=='--product-python' or arg.startswith('--product-python=') for arg in config.invocation_params.args):
            raise pytest.UsageError('PRODUCT_PYTHON_REQUIRED: oracle invocation must name its interpreter')
        from gepetto_devinfra import revisions
        from pathlib import Path
        from tests.product_reference import reference
        selected=revisions.selected_binding(reference().root)
        if Path(__file__).resolve().parents[1]!=Path(selected['export']).resolve():
            raise pytest.UsageError('ORACLE_EXPORT_MISMATCH')
        revisions.executing_identity(reference().root)


@pytest.fixture(scope="session")
def product_reference():
    product = reference()
    if not product.root.is_dir() or not product.python.is_file():
        pytest.fail("Explicit product root and interpreter must exist")
    return product



@pytest.fixture(scope='session', autouse=True)
def verified_tool_fixture(request):
    binary_store=None
    if request.config.getoption("--gepetto-product-oracle",default=False):
        from gepetto_devinfra import revisions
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
