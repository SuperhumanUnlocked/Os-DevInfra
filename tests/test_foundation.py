from pathlib import Path

import gepetto_devinfra


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_package_imports_from_this_repo():
    assert Path(gepetto_devinfra.__file__).resolve() == (
        REPO_ROOT / "gepetto_devinfra" / "__init__.py"
    ).resolve()
