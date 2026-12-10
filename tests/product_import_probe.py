import importlib
from pathlib import Path


def prove(product_root, tool_root):
    product = importlib.import_module("os_organism")
    tool = importlib.import_module("os_devinfra")
    engine = importlib.import_module("os_devinfra.quality")
    assert Path(product.__file__).resolve() == (
        Path(product_root) / "os_organism/__init__.py"
    ).resolve()
    assert Path(tool.__file__).resolve() == (
        Path(tool_root) / "os_devinfra/__init__.py"
    ).resolve()
    assert Path(engine.__file__).resolve() == (
        Path(tool_root) / "os_devinfra/quality/__init__.py"
    ).resolve()
