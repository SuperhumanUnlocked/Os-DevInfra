"""Synthetic product facts; the executable engine always comes from the tool root."""
from pathlib import Path
import os
from tests.product_reference import reference

TOOL_ROOT = Path(__file__).resolve().parents[1]

def product_pythonpath(product_root):
    return str(product_root) + os.pathsep + str(TOOL_ROOT)

def seed_product(root):
    root = Path(root)
    for rel in ("Gepetto/__init__.py", "Gepetto/E3/__init__.py", "Gepetto/E3/devtools/provenance.py"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Synthetic product candidate marker; no engine implementation.\n", encoding="utf-8")
    (root / "pytest.ini").write_text("[pytest]\ntestpaths = Gepetto\n", encoding="utf-8")
    # This is the real oracle that the product-baseline dev.provenance selector runs;
    # it imports the external DevInfra helper, never an embedded engine.
    oracle = root / "Gepetto/E3/devtools/tests/test_provenance.py"
    oracle.parent.mkdir(parents=True, exist_ok=True)
    oracle.write_bytes((TOOL_ROOT / "tests/devtools/test_provenance.py").read_bytes())



def hook_source(name):
    return reference().root / ".githooks" / name


def copy_product_hook(name, destination):
    raw = hook_source(name).read_bytes()
    if name == "pre-push":
        old = b"Gepetto.E3.quality.integration"
        assert raw.count(old) == 1, "AP-3c tripwire: remove/update fixture substitution when live hook changes"
        raw = raw.replace(old, b"gepetto_devinfra.quality.integration")
    Path(destination).write_bytes(raw)


def install_fixture_interpreters(product_root):
    """Self-test-only canonical/product-world venv facades, never real provider setup."""
    import shutil
    import sys
    import sysconfig
    from gepetto_devinfra.quality.worlds import WORLD_ROOTS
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
