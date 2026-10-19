import importlib.util
from pathlib import Path
import sys

import gepetto_devinfra


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_package_imports_from_this_repo():
    assert Path(gepetto_devinfra.__file__).resolve() == (
        REPO_ROOT / "gepetto_devinfra" / "__init__.py"
    ).resolve()


def test_interpreter_is_local_python_314():
    assert sys.version_info[:2] == (3, 14)
    assert Path(sys.prefix).resolve() == (REPO_ROOT / ".venv").resolve()


def test_product_namespace_is_not_importable():
    assert importlib.util.find_spec("Gepetto") is None
