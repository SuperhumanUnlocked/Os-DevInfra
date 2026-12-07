"""The real Product binding a self-test may use: explicit, or none at all.

BL-203 (MUST 4). There is no default Product location and no default
interpreter: `--product-root` and `--product-python` are given together or not
at all (`tests/conftest.py`). A test that reaches `reference()` without them is
SKIPPED with the reason, wherever it asks -- at module import, in a fixture or
in a test body -- rather than falling back to a machine path or to the
interpreter running this suite.
"""

from dataclasses import dataclass
from pathlib import Path

import pytest

#: The one skip reason for every test that needs a real Product binding.
BINDING_REQUIRED = (
    "PRODUCT_BINDING_REQUIRED: this test reads a real Product; pass both "
    "--product-root and --product-python"
)


@dataclass(frozen=True)
class ProductReference:
    root: Path
    python: Path


_reference = None


def configure(root, python):
    """Bind both, or unbind when neither is given; the caller refuses one alone."""
    global _reference
    if root is None and python is None:
        _reference = None
        return
    _reference = ProductReference(Path(root).resolve(), Path(python).resolve())


def reference():
    if _reference is None:
        pytest.skip(BINDING_REQUIRED, allow_module_level=True)
    return _reference


def interpreter_identity(example: str) -> str:
    """A test context's `<path>|<major.minor>` interpreter identity.

    The engine resolves this value (consumer collection checks that the
    interpreter belongs to a Product), so a context must not hard-code a
    machine path the Product has moved away from. Bound: the explicit
    `--product-python`, with the example's version label. Unbound: the example
    literal, which nothing resolves -- every test that would resolve it reaches
    `reference()` first and skips. Never a default interpreter.
    """
    if _reference is None:
        return example
    return f"{_reference.python}|{example.rsplit('|', 1)[1]}"
