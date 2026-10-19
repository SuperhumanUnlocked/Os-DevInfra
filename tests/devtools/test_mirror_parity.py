"""The three external-tool manifests cover the live quality package and its imports.

Harnesses seed product markers/oracles only. These declarations describe the
DevInfra modules each harness must load from its explicit tool root. Their
parity, import closure and non-vacuity checks retain the original guard's
property without requiring any engine module inside a product candidate.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
QUALITY_DIR = "gepetto_devinfra/quality"


def _list_from(module_path: str, name: str) -> tuple[str, ...]:
    """Read a mirror list out of its module by AST, without importing it.

    `test_lane_exec` imports pytest fixtures and resolves PowerShell at import
    time; parsing keeps this guard independent of whether that module can be
    imported in the current environment.
    """
    tree = ast.parse((REPO_ROOT / module_path).read_text(encoding="utf-8"))
    for node in tree.body:
        # Both spellings: `_MIRRORED = (...)` and the annotated
        # `MIRRORED_MODULES: tuple[str, ...] = (...)`.
        if isinstance(node, ast.AnnAssign):
            targets = [node.target]
        elif isinstance(node, ast.Assign):
            targets = node.targets
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id == name and node.value is not None:
                return tuple(ast.literal_eval(node.value))
    raise AssertionError(f"{module_path} has no top-level {name}")


MIRROR_LISTS = {
    "drill_harness.MIRRORED_MODULES": ("tests/drills/drill_harness.py", "MIRRORED_MODULES"),
    "dev_lanes_harness._MIRRORED": ("tests/devtools/dev_lanes_harness.py", "_MIRRORED"),
    "test_lane_exec._MIRRORED": ("tests/devtools/test_lane_exec.py", "_MIRRORED"),
}
LIST_NAMES = sorted(MIRROR_LISTS)


@pytest.fixture(scope="module")
def quality_modules() -> set[str]:
    """Every module actually in the quality package, from disk."""
    found = {
        f"{QUALITY_DIR}/{path.name}"
        for path in (REPO_ROOT / QUALITY_DIR).glob("*.py")
    }
    assert len(found) > 10, f"only {len(found)} quality modules found; the proof would be vacuous"
    return found


@pytest.fixture(scope="module")
def mirror_lists() -> dict[str, tuple[str, ...]]:
    return {name: _list_from(*spec) for name, spec in MIRROR_LISTS.items()}


def _intra_package_imports(module_path: str) -> set[str]:
    """Repo-relative paths this module imports from inside `Gepetto`, by AST.

    Handles both the relative form (`from .catalog import`, `from ..devtools.x
    import`) and the absolute one (`from gepetto_devinfra.quality.x import`). A package
    import resolves to that package's `__init__.py`.
    """
    path = REPO_ROOT / module_path
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package = module_path.rsplit("/", 1)[0].split("/")      # e.g. Gepetto,E3,quality
    out: set[str] = set()
    for node in ast.walk(tree):
        parts: list[str] | None = None
        if isinstance(node, ast.ImportFrom):
            if node.level:                                   # relative
                base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
                parts = list(base) + (node.module.split(".") if node.module else [])
            elif node.module and node.module.split(".")[0] == "gepetto_devinfra":
                parts = node.module.split(".")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "gepetto_devinfra":
                    out |= _resolve(alias.name.split("."))
            continue
        if parts:
            out |= _resolve(parts)
    return out


def _resolve(parts: list[str]) -> set[str]:
    """A dotted path -> the repo-relative file(s) that import needs present."""
    candidate = "/".join(parts) + ".py"
    package_init = "/".join(parts) + "/__init__.py"
    resolved = set()
    if (REPO_ROOT / candidate).is_file():
        resolved.add(candidate)
    if (REPO_ROOT / package_init).is_file():
        resolved.add(package_init)
    return resolved


class TestMirrorParity:
    @pytest.mark.parametrize("name", LIST_NAMES)
    def test_list_mirrors_every_quality_module(self, name, mirror_lists, quality_modules):
        listed = {entry for entry in mirror_lists[name] if entry.startswith(QUALITY_DIR + "/")}
        missing = sorted(quality_modules - listed)
        stale = sorted(listed - quality_modules)
        assert missing == [], (
            f"{name} does not mirror {len(missing)} quality module(s); a disposable "
            f"lane root built from it fails on import: {missing}"
        )
        assert stale == [], (
            f"{name} mirrors {len(stale)} module(s) that no longer exist: {stale}"
        )

    @pytest.mark.parametrize("name", LIST_NAMES)
    def test_every_mirrored_module_closes_its_imports(self, name, mirror_lists):
        """The half parity cannot see: an import added to an already-listed module."""
        listed = set(mirror_lists[name])
        unmirrored: dict[str, set[str]] = {}
        for entry in sorted(listed):
            if not entry.endswith(".py") or not (REPO_ROOT / entry).is_file():
                continue
            needed = _intra_package_imports(entry) - listed
            if needed:
                unmirrored[entry] = needed
        assert unmirrored == {}, (
            f"{name} mirrors modules whose own imports are not mirrored, so the "
            f"lane root imports something it does not have: "
            + "; ".join(f"{k} -> {sorted(v)}" for k, v in sorted(unmirrored.items()))
        )

    def test_the_three_lists_agree_with_each_other(self, mirror_lists):
        """They mirror the same tree for the same reason; divergence is a defect
        in whichever one was edited alone."""
        quality = {
            name: {e for e in entries if e.startswith(QUALITY_DIR + "/")}
            for name, entries in mirror_lists.items()
        }
        reference = quality[LIST_NAMES[0]]
        for name in LIST_NAMES[1:]:
            assert quality[name] == reference, (
                f"{name} and {LIST_NAMES[0]} mirror different quality module sets: "
                f"only in {name}: {sorted(quality[name] - reference)}; "
                f"only in {LIST_NAMES[0]}: {sorted(reference - quality[name])}"
            )

    def test_the_closure_check_can_see_a_real_import(self):
        """Non-vacuity: the AST walker must actually find the cross-package import
        that parity alone would miss."""
        needed = _intra_package_imports(f"{QUALITY_DIR}/catalog_devinfra.py")
        assert "gepetto_devinfra/devtools/dep_surface.py" in needed, needed
        assert f"{QUALITY_DIR}/contracts.py" in needed, needed
