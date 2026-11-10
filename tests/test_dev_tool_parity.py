"""Dev-tool parity: DevInfra's dev tooling is the Product root world's, so no helper exists in one lane only.

Compared against the configured Product root (`--product-root`), from files alone:
the dev dependency group, the locked version of every package DevInfra locks, and
the Python pin. Nothing is imported from the Product and nothing touches the network.
A red result is Lane 9's catch-up work (FACT_SHEET.md "Dev-tool parity"), never a
Product blocker: Product plans never select DevInfra self-tests.
"""

from __future__ import annotations

import copy
import re
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from tests.product_reference import reference

DEVINFRA_ROOT = Path(__file__).resolve().parents[1]
#: Dev-group entries DevInfra may carry beyond the Product group, each with its reason.
DEVINFRA_OWN_DEV = {
    "psutil": "imported by DevInfra self-test harnesses; a Product runtime dependency, not a Product dev tool",
}
CATCH_UP = (
    "catch-up (Lane 9, next work start): copy the Product dev group and .python-version "
    "into DevInfra, re-lock with `uv lock -P <package>==<Product version> ...`, then "
    "`uv sync --locked` -- FACT_SHEET.md \"Dev-tool parity\""
)


@dataclass(frozen=True)
class World:
    root: Path
    pyproject: dict
    lock: dict
    python_pin: str


def load_world(root: Path) -> World:
    return World(
        root=root,
        pyproject=tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")),
        lock=tomllib.loads((root / "uv.lock").read_text(encoding="utf-8")),
        python_pin=(root / ".python-version").read_text(encoding="utf-8").strip(),
    )


def normalize(name: str) -> str:
    """PEP 503, the spelling `uv.lock` uses."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(text: str) -> str:
    return normalize(re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", text).group(1))


def dev_group(world: World) -> dict[str, str]:
    """package -> requirement text (whitespace-free) of the `dev` dependency group."""
    entries = world.pyproject.get("dependency-groups", {}).get("dev", [])
    return {requirement_name(text): re.sub(r"\s+", "", text) for text in entries if isinstance(text, str)}


def locked_versions(world: World) -> dict[str, str]:
    """package -> version for every registry package; the virtual project itself excluded."""
    return {
        normalize(package["name"]): package["version"]
        for package in world.lock["package"]
        if not {"virtual", "editable"} & set(package.get("source", {}))
    }


def dev_group_drift(devinfra: World, product: World) -> list[str]:
    ours, theirs = dev_group(devinfra), dev_group(product)
    drift = [f"dev tool {name}: missing in DevInfra, Product declares {theirs[name]!r}"
             for name in sorted(set(theirs) - set(ours))]
    drift += [f"dev tool {name}: DevInfra declares {ours[name]!r}, Product {theirs[name]!r}"
              for name in sorted(set(theirs) & set(ours)) if ours[name] != theirs[name]]
    drift += [f"dev tool {name}: declared only in DevInfra ({ours[name]!r}) without a DEVINFRA_OWN_DEV reason"
              for name in sorted(set(ours) - set(theirs) - set(DEVINFRA_OWN_DEV))]
    return drift


def locked_version_drift(devinfra: World, product: World) -> list[str]:
    ours, theirs = locked_versions(devinfra), locked_versions(product)
    drift = [f"locked {name}: DevInfra {ours[name]}, Product {theirs.get(name, 'not locked')}"
             for name in sorted(ours) if ours[name] != theirs.get(name)]
    drift += [f"locked {name}: not locked in DevInfra, Product {theirs[name]}"
              for name in sorted(set(dev_group(product)) - set(ours)) if name in theirs]
    return drift


def python_pin_drift(devinfra: World, product: World) -> list[str]:
    drift = []
    if devinfra.python_pin != product.python_pin:
        drift.append(f".python-version: DevInfra {devinfra.python_pin!r}, Product {product.python_pin!r}")
    ours = devinfra.pyproject["project"].get("requires-python")
    theirs = product.pyproject["project"].get("requires-python")
    if ours != theirs:
        drift.append(f"requires-python: DevInfra {ours!r}, Product {theirs!r}")
    return drift


#: aspect -> comparison; every row runs against the live Product root.
CHECKS = {
    "dev-group": dev_group_drift,
    "locked-versions": locked_version_drift,
    "python-pin": python_pin_drift,
}


def refusal(aspect: str, product: World, drift: list[str]) -> str:
    return (f"DevInfra {aspect} differs from the Product root {product.root}:\n  "
            + "\n  ".join(drift) + f"\n{CATCH_UP}")


@pytest.fixture(scope="module")
def worlds() -> tuple[World, World]:
    return load_world(DEVINFRA_ROOT), load_world(reference().root)


@pytest.mark.parametrize("aspect", CHECKS)
def test_devinfra_matches_the_product_root(worlds, aspect):
    devinfra, product = worlds
    drift = CHECKS[aspect](devinfra, product)
    assert not drift, refusal(aspect, product, drift)


def test_the_comparison_is_not_vacuous(worlds):
    devinfra, product = worlds
    # Guards the proof, not a count: the Product dev group is real and fully compared.
    assert {"pytest", "ruff", "basedpyright", "ty"} <= set(dev_group(product))
    assert set(dev_group(product)) <= set(locked_versions(devinfra))
    assert product.python_pin and devinfra.python_pin


def _bump_locked(world: World, name: str) -> World:
    lock = copy.deepcopy(world.lock)
    next(p for p in lock["package"] if normalize(p["name"]) == name)["version"] = "0.0.0"
    return replace(world, lock=lock)


def _drop_dev_tool(world: World, name: str) -> World:
    pyproject = copy.deepcopy(world.pyproject)
    group = pyproject["dependency-groups"]["dev"]
    group[:] = [text for text in group if requirement_name(text) != name]
    return replace(world, pyproject=pyproject)


#: (mutated side, mutation, aspect expected red, text the refusal must name)
DRIFTS = {
    "deviating-version": ("product", lambda w: _bump_locked(w, "pytest"), "locked-versions", "locked pytest:"),
    "missing-tool": ("devinfra", lambda w: _drop_dev_tool(w, "ruff"), "dev-group", "dev tool ruff: missing in DevInfra"),
    "differing-pin": ("devinfra", lambda w: replace(w, python_pin="3.14.0"), "python-pin", ".python-version:"),
}


@pytest.mark.parametrize("case", DRIFTS)
def test_a_drift_is_named_with_its_catch_up(worlds, case):
    """The red half, on in-memory copies: the live Product files are never touched."""
    side, mutate, aspect, named = DRIFTS[case]
    devinfra, product = worlds
    devinfra, product = (mutate(devinfra), product) if side == "devinfra" else (devinfra, mutate(product))
    drift = CHECKS[aspect](devinfra, product)
    assert any(named in item for item in drift), drift
    assert "uv lock -P" in refusal(aspect, product, drift)
