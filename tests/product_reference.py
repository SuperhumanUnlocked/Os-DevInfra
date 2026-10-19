from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProductReference:
    root: Path
    python: Path


_reference = None


def configure(root, python):
    global _reference
    _reference = ProductReference(Path(root).resolve(), Path(python).resolve())


def reference():
    if _reference is None:
        raise RuntimeError("Product reference must be supplied by the test configuration")
    return _reference
