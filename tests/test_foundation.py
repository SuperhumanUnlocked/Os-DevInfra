from pathlib import Path

import os_devinfra


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_package_imports_from_this_repo():
    assert Path(os_devinfra.__file__).resolve() == (
        REPO_ROOT / "os_devinfra" / "__init__.py"
    ).resolve()
