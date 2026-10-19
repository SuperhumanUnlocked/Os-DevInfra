import importlib
import importlib.util
import os
from pathlib import Path
import pkgutil
import subprocess
import sys

from tests.product_import_probe import prove


TOOL_ROOT = Path(__file__).resolve().parents[1]


def test_devinfra_engine_imports_without_product():
    import gepetto_devinfra.quality as quality

    assert Path(quality.__file__).resolve() == TOOL_ROOT / "gepetto_devinfra/quality/__init__.py"
    for module in pkgutil.iter_modules(quality.__path__, quality.__name__ + "."):
        importlib.import_module(module.name)
    assert importlib.util.find_spec("Gepetto") is None


def test_product_interpreter_contract(product_reference):
    if Path(sys.executable).resolve() == product_reference.python:
        prove(product_reference.root, TOOL_ROOT)
        return
    environment = {
        **os.environ,
        "PYTHONPATH": str(TOOL_ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    code = (
        "from tests.product_import_probe import prove; "
        f"prove({str(product_reference.root)!r}, {str(TOOL_ROOT)!r})"
    )
    completed = subprocess.run(
        [str(product_reference.python), "-B", "-c", code],
        cwd=product_reference.root,
        env=environment, capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
