"""One plan-free product provider smoke; every output belongs to tool scratch."""
from pathlib import Path
import argparse
import importlib
import json
import os
import sys

from gepetto_devinfra.quality.execution import run_product_pytest, TimeoutDecision
from gepetto_devinfra.quality.gepetto_node_trace import PLUGIN_MODULE, TRACE_OPTION
from gepetto_devinfra.quality.member_coverage import load_node_trace

NODE = "Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity::test_a_divergent_version_is_caught"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--product-root", type=Path, required=True)
    parser.add_argument("--canonical-python", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    canonical = args.canonical_python.resolve()
    assert Path(sys.executable).resolve() == canonical
    tool = Path(__file__).resolve().parents[1]
    scratch = args.scratch.resolve()
    assert tool in scratch.parents and args.product_root.resolve() not in scratch.parents
    scratch.mkdir(parents=True, exist_ok=True)
    trace = scratch / "reported.nodeids"
    argv = (str(canonical), "-m", "pytest", "-p", PLUGIN_MODULE,
            TRACE_OPTION + "=" + str(trace), NODE, "-q", "-p", "no:cacheprovider",
            "--rootdir", str(args.product_root.resolve()),
            "--basetemp=" + str(scratch / "pytest"))
    result = run_product_pytest(argv, args.product_root, canonical, "root",
        inherit_addopts=False, timeout=TimeoutDecision(120.0, "bounded product smoke"))
    assert result.returncode == 0, result.stdout + result.stderr
    recorded = load_node_trace(trace)
    assert set(recorded.nodes) == {NODE}
    product = importlib.import_module("Gepetto")
    package = importlib.import_module("gepetto_devinfra")
    assert Path(product.__file__).resolve().is_relative_to(args.product_root.resolve())
    assert Path(package.__file__).resolve().is_relative_to(tool)
    print(json.dumps({"smoke": "PASS", "engine_python": str(canonical),
        "product_origin": product.__file__, "tool_origin": package.__file__,
        "plugin": PLUGIN_MODULE, "trace_node": NODE,
        "child_provenance": "startup/finish guards passed", "returncode": result.returncode}))


if __name__ == "__main__":
    main()
