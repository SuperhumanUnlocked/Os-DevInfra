import importlib
from pathlib import Path


def prove(product_root, tool_root):
    product = importlib.import_module("Gepetto")
    tool = importlib.import_module("gepetto_devinfra")
    engine = importlib.import_module("gepetto_devinfra.quality")
    assert Path(product.__file__).resolve() == (
        Path(product_root) / "Gepetto/__init__.py"
    ).resolve()
    assert Path(tool.__file__).resolve() == (
        Path(tool_root) / "gepetto_devinfra/__init__.py"
    ).resolve()
    assert Path(engine.__file__).resolve() == (
        Path(tool_root) / "gepetto_devinfra/quality/__init__.py"
    ).resolve()
