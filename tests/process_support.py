"""Synthetic product facts; the executable engine always comes from the tool root."""
from pathlib import Path
import os
from tests.product_reference import reference

TOOL_ROOT = Path(__file__).resolve().parents[1]


def fixture_git_env(config_home, *, environ=None):
    """Strip ambient Git overrides; keep local config and use an owned global file."""
    config_home = Path(config_home if config_home is not None else _FIXTURE_DEFAULT.parent / 'git-config').resolve()
    config_home.mkdir(parents=True, exist_ok=True)
    global_config = config_home / 'gitconfig'
    if not global_config.exists():
        global_config.write_text('', encoding='utf-8')
    env = {key: value for key, value in
           (os.environ if environ is None else environ).items()
           if not key.upper().startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=str(global_config),
               GIT_TERMINAL_PROMPT='0')
    return env


def product_pythonpath(product_root):
    return str(product_root) + os.pathsep + str(TOOL_ROOT)

def verified_product_pythonpath(product_root, *, require_run=False):
    """Real engine children use the selected export, never mutable fixture code."""
    from os_devinfra import revisions
    selected = revisions.selected_binding(product_root, require_run=require_run)
    return str(product_root) + os.pathsep + selected['export']


def bound_controller(product_root):
    from os_devinfra import revisions
    return Path(revisions.selected_binding(product_root, require_run=True)['export']) / 'tools/dev-lanes.ps1'


def seed_product(root):
    root = Path(root)
    for rel in ("os_organism/__init__.py", "os_organism/E3/__init__.py", "os_organism/E3/devtools/provenance.py"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Synthetic product candidate marker; no engine implementation.\n", encoding="utf-8")
    (root / "pytest.ini").write_text("[pytest]\ntestpaths = os_organism\n", encoding="utf-8")
    # This is the real oracle that the product-baseline dev.provenance selector runs;
    # it imports the external DevInfra helper, never an embedded engine.
    oracle = root / "os_organism/E3/devtools/tests/test_provenance.py"
    oracle.parent.mkdir(parents=True, exist_ok=True)
    oracle.write_bytes((TOOL_ROOT / "tests/devtools/test_provenance.py").read_bytes())
    verify = root / "tools/Invoke-EnvironmentProvision.ps1"
    verify.parent.mkdir(parents=True, exist_ok=True)
    verify.write_bytes(CONFORMING_VERIFY.encode("utf-8"))


#: The synthetic candidate's Verify (BL-206 AP-B6): the contract's complete
#: conforming answer for the worlds a gate asks about (Root, Assessment), with
#: every field Verify reports -- the asked root, the world interpreter laid out
#: from it, a pin, a lock digest, INSTALLED=conforms -- and no environment
#: checked. A gate asks it before and after each Python batch; a fixture
#: candidate has no provisioned worlds.
CONFORMING_VERIFY = """# Synthetic product candidate: the Verify contract's conforming answer, nothing checked.
param([string]$RepoRoot, [string]$Action, [string]$Worlds)
$layout = [ordered]@{ Root = ''; Assessment = 'os_organism\\E3\\assessment' }
foreach ($world in @($layout.Keys) | Where-Object { $_ -in ($Worlds -split ',') }) {
    $dir = if ($layout[$world]) { Join-Path $RepoRoot $layout[$world] } else { $RepoRoot }
    $python = Join-Path $dir '.venv\\Scripts\\python.exe'
    "WORLD=$world RESULT=PASS ROOT=$RepoRoot PYTHON=$python PIN=3.14.10 LOCK=sha256:$('0' * 64) INSTALLED=conforms REASON=$Action passed"
}
'RESULT=PASS'
'EXIT_CODE=0'
exit 0
"""



def hook_source(name):
    return reference().root / ".githooks" / name


def copy_product_hook(name, destination):
    raw = hook_source(name).read_bytes()
    Path(destination).write_bytes(raw)


def accept_world_environment(monkeypatch):
    """Stand in for the candidate's Verify in a test whose candidate is no real lane.

    The gate CLIs ask `tools/Invoke-EnvironmentProvision.ps1 -Action Verify`
    before and after every Python batch (BL-206 AP-B6); a synthetic candidate has
    neither the script nor provisioned worlds. Every call passes. Returns the
    `(moment, worlds)` of each call, so a test can still see that it was asked.
    """
    from os_devinfra.quality import world_environment
    calls = []

    def verify(check, moment):
        calls.append((moment, check.worlds))
        return 0.0
    monkeypatch.setattr(world_environment, "verify_world_environment", verify)
    return calls


def install_fixture_interpreters(product_root):
    """Self-test-only canonical/product-world venv facades, never real provider setup."""
    import shutil
    import sys
    import sysconfig
    from os_devinfra.quality.worlds import WORLD_ROOTS
    roots = [Path(product_root), *(Path(product_root) / relative for relative in WORLD_ROOTS.values())]
    for world in roots:
        venv = world / ".venv"
        scripts = venv / "Scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sys.executable, scripts / "python.exe")
        shutil.copy2(Path(sys.prefix) / "pyvenv.cfg", venv / "pyvenv.cfg")
        site = venv / "Lib/site-packages"
        site.mkdir(parents=True, exist_ok=True)
        (site / "selftest-runtime.pth").write_text(sysconfig.get_paths()["purelib"] + "\n", encoding="utf-8")
    return Path(product_root) / ".venv/Scripts/python.exe"


_FIXTURE_SOURCE = None
_FIXTURE_SHA = None
_FIXTURE_POOL = None
_FIXTURE_DEFAULT = None
_FIXTURE_CURRENT_PRODUCT = None
_FIXTURE_INSTALLED = {}


def initialize_revision_fixture(base, *, binary_store=None):
    import shutil
    import subprocess
    global _FIXTURE_SOURCE, _FIXTURE_SHA, _FIXTURE_POOL, _FIXTURE_DEFAULT
    base = Path(base)
    source = base / 'tool-source'
    source.mkdir()
    for directory in ('os_devinfra', 'tests', 'docs'):
        for path in (TOOL_ROOT / directory).rglob('*'):
            if path.is_file() and path.suffix in ('.py', '.md'):
                target = source / path.relative_to(TOOL_ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
    for path in (TOOL_ROOT / 'tools').glob('*'):
        if path.is_file() and path.suffix in ('.ps1', '.py', '.md'):
            target = source / path.relative_to(TOOL_ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    manifest = source / 'tools/bin/manifest.toml'
    manifest.parent.mkdir(parents=True)
    shutil.copyfile(TOOL_ROOT / 'tools/bin/manifest.toml', manifest)
    (source / '.gitattributes').write_text('* text=auto eol=lf\n*.ps1 text eol=lf\n', encoding='utf-8')
    def git(root, *args):
        result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True,
                                env=fixture_git_env(base / 'git-config'))
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout.strip()
    git(source, 'init', '-b', 'master')
    git(source, 'config', 'user.name', 'Synthetic tested tool')
    git(source, 'config', 'user.email', 'tool@example.invalid')
    git(source, 'add', '.')
    git(source, '-c', 'core.hooksPath=NUL', 'commit', '-m', 'tested tool snapshot')
    _FIXTURE_SOURCE = source
    _FIXTURE_SHA = git(source, 'rev-parse', 'HEAD')
    _FIXTURE_DEFAULT = base / 'shell-product'
    _FIXTURE_DEFAULT.mkdir()
    git(_FIXTURE_DEFAULT, 'init', '-b', 'master')
    from os_devinfra import revisions
    common = revisions.common_directory(_FIXTURE_DEFAULT)
    export = revisions.build_export(source, _FIXTURE_SHA, common)
    if binary_store is None:
        revisions.populate_binaries(export, common, TOOL_ROOT / 'tools/bin')
    else:
        target=common/'gepetto-devinfra/bin-store'
        target.mkdir(parents=True)
        for _name,asset,_exe,_members in revisions._manifest(export):
            shutil.copytree(Path(binary_store)/asset,target/asset)
        revisions.resolve_binaries(export,common)
    _FIXTURE_POOL = common / 'gepetto-devinfra/bin-store'
    install_tool_export(_FIXTURE_DEFAULT)


def install_tool_export(product_root=None, *, copied=False):
    import errno
    import shutil
    from os_devinfra import revisions
    global _FIXTURE_CURRENT_PRODUCT
    root = Path(product_root or _FIXTURE_DEFAULT).resolve()
    _FIXTURE_CURRENT_PRODUCT = root
    common = revisions.common_directory(root)
    if common not in _FIXTURE_INSTALLED:
        store = common / 'gepetto-devinfra/bin-store'
        if store != _FIXTURE_POOL:
            for path in _FIXTURE_POOL.rglob('*'):
                target = store / path.relative_to(_FIXTURE_POOL)
                if path.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                elif not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # The pool is disposable test data, never the live source binaries.
                    try:
                        os.link(path, target)
                    except OSError as exc:
                        # Windows reports ERROR_NOT_SAME_DEVICE (17); POSIX uses EXDEV.
                        if exc.errno != errno.EXDEV and getattr(exc, 'winerror', None) != 17:
                            raise
                        shutil.copy2(path, target)
        # A copied universe already carries its activation; verifying it is enough.
        if not copied:
            revisions.activate(root, _FIXTURE_SHA, source_root=_FIXTURE_SOURCE, pl=True)
        _FIXTURE_INSTALLED[common] = revisions.selected_binding(root)
    return _FIXTURE_INSTALLED[common]


def copy_fixture_universe(template, destination, work_roots):
    """Byte-copy a built fixture universe into `destination` and make it its own.

    A copy is only as good as a fresh build if nothing in it still names the
    template. Measured for every copied shape (BL-178 WO-1f-D), the one file that
    does is each clone's `.git/config` (the origin URL), so a push would land in
    the template's origin. The binary store is re-linked from the pool instead
    of copied (121 MB per copy); exports are copied as plain files, because
    tests tamper with them.
    """
    import shutil
    import subprocess
    template, destination = Path(template).resolve(), Path(destination).resolve()
    ignore = lambda folder, names: ['bin-store'] if Path(folder).name == 'gepetto-devinfra' else []
    shutil.copytree(template, destination, dirs_exist_ok=True, ignore=ignore)
    # Git config escapes a backslash path; raw and posix forms are rewritten too.
    pairs = [(old.encode(), new.encode()) for old, new in (
        (str(template).replace('\\', '\\\\'), str(destination).replace('\\', '\\\\')),
        (str(template), str(destination)),
        (template.as_posix(), destination.as_posix()),
    )]
    for root in work_roots:
        root = destination / root
        config = root / '.git' / 'config'
        raw = config.read_bytes()
        for old, new in pairs:
            raw = raw.replace(old, new)
        config.write_bytes(raw)
        # Copied index stat data never matches the new files; refresh it once here
        # so the first status a test takes is not also an index rewrite.
        subprocess.run(['git', '-C', str(root), 'update-index', '-q', '--refresh'], capture_output=True, check=False,
                       env=fixture_git_env(destination / 'git-config'))
        install_tool_export(root, copied=True)
    return destination


def fixture_binding(product_root):
    return install_tool_export(product_root)['binding']


def fixture_binary(name, product_root=None):
    from os_devinfra import revisions
    if product_root is None:
        install_tool_export()
    selected = revisions.selected_binding(product_root or _FIXTURE_DEFAULT, binary_names=(name,))
    return Path(selected['binaries'][name])



def inprocess_fixture_identity(product_root=None):
    from os_devinfra import revisions
    selected = revisions.selected_binding(product_root or _FIXTURE_CURRENT_PRODUCT)
    return selected['binding']['revision'], selected['binding']['export_identity']


def install_dispatch_export(product_root, source_root):
    """Publish a test-specific Git source, preserving real verified dispatch."""
    import subprocess
    from os_devinfra import revisions
    source=Path(source_root).resolve()
    def git(*args):
        result=subprocess.run(['git','-C',str(source),*args],capture_output=True,text=True,check=True,
                              env=fixture_git_env(source.parent / 'git-config'))
        return result.stdout.strip()
    (source/'.gitignore').write_text('tools/bin/*\n!tools/bin/manifest.toml\n__pycache__/\n*.pyc\n',encoding='utf-8')
    (source/'.gitattributes').write_text('* text=auto eol=lf\n*.ps1 text eol=lf\n',encoding='utf-8')
    git('init','-b','master');git('config','user.name','Disposable dispatch source');git('config','user.email','dispatch@example.invalid')
    git('add','-A');git('-c','core.hooksPath=NUL','commit','-m','synthetic dispatch contract')
    sha=git('rev-parse','HEAD')
    revisions.activate(product_root,sha,source_root=source,pl=True)
    common=revisions.common_directory(product_root)
    selected=revisions.selected_binding(product_root)
    _FIXTURE_INSTALLED[common]=selected
    return selected


_ORCHESTRATION_SOURCE = None
_ORCHESTRATION_SHA = None
_ORCHESTRATION_PRODUCTS = set()


def install_orchestration_export(product_root):
    """Only a disposable committed harness revision changes its catalog factory."""
    import subprocess
    from os_devinfra import revisions
    global _ORCHESTRATION_SOURCE, _ORCHESTRATION_SHA
    def git(root, *args):
        result=subprocess.run(['git','-C',str(root),*args],capture_output=True,text=True,
                              env=fixture_git_env(_FIXTURE_SOURCE.parent / 'git-config'))
        assert result.returncode==0,result.stdout+result.stderr
        return result.stdout.strip()
    if _ORCHESTRATION_SOURCE is None:
        source=_FIXTURE_SOURCE.parent/'orchestration-source'
        git(_FIXTURE_SOURCE.parent,'clone',str(_FIXTURE_SOURCE),str(source))
        git(source,'config','user.name','Synthetic drill catalog')
        git(source,'config','user.email','drill@example.invalid')
        catalog=source/'os_devinfra/quality/catalog.py'
        with catalog.open('a',encoding='utf-8') as stream:
            stream.write('\ndef representative_catalog(required_context):\n    from tests.orchestration_catalog import drill_catalog\n    return drill_catalog(required_context)\n')
            # BL-182: every production entry builds through `candidate_catalog`.
            stream.write('\ndef candidate_catalog(required_context, *_candidate):\n    return representative_catalog(required_context)\n')
        git(source,'add','.')
        git(source,'-c','core.hooksPath=NUL','commit','-m','disposable v2 orchestration catalog')
        _ORCHESTRATION_SOURCE=source
        _ORCHESTRATION_SHA=git(source,'rev-parse','HEAD')
    root=Path(product_root).resolve()
    install_tool_export(root)
    revisions.activate(root,_ORCHESTRATION_SHA,source_root=_ORCHESTRATION_SOURCE,pl=True)
    _FIXTURE_INSTALLED[revisions.common_directory(root)]=revisions.selected_binding(root)
    _ORCHESTRATION_PRODUCTS.add(root)
    return _FIXTURE_INSTALLED[revisions.common_directory(root)]


def catalog_for_fixture(product_root, context):
    if Path(product_root).resolve() in _ORCHESTRATION_PRODUCTS:
        from tests.orchestration_catalog import drill_catalog
        return drill_catalog(context)
    # BL-182: the catalog `integration._catalog` builds in that repository -- from
    # its own candidate inventory, collected with the context's interpreter.
    from os_devinfra.quality import candidate_catalog
    return candidate_catalog(context, Path(product_root).resolve(),
                             Path(context.interpreter_identity.partition('|')[0]))
