"""BL-206 AP-A1: gate environment admission and its Python entry points.

The failure this protects against: every gate child copies the caller's
environment. An instance/root variable binds Product code to a real
installation's state. A malformed GIT_CONFIG_* set kills every Git call in the
run, and that surfaces as unrelated failures or as a refusal blamed on the
wrong cause. The validation table runs once against the function. Each entry
point then proves it is wired by refusing in a child process: the variables are
set only in that child's environment, never in this process. The wrapper's T0
restatement is proven in tests/devtools/test_lane_exec.py::TestGateEnvironment.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from os_devinfra.quality import ContractError
from os_devinfra.quality.gate_environment import (
    INSTANCE_VARIABLES,
    admit_gate_environment,
    gate_environment_refusals,
)

REPO = Path(__file__).resolve().parents[2]
#: Every VALUE below; no diagnostic may repeat it.
VALUE = "gate-environment-value-never-printed"
#: A key spelling no diagnostic may repeat either: a KEY is a variable's value too.
KEY = "Gate-Env.Sub Section_1.name-2"


def _git(count, *pairs):
    """A GIT_CONFIG_* set: `pairs` are (key, value), None leaves a variable out."""
    environment = {"GIT_CONFIG_COUNT": count}
    for index, (key, value) in enumerate(pairs):
        if key is not None:
            environment[f"GIT_CONFIG_KEY_{index}"] = key
        if value is not None:
            environment[f"GIT_CONFIG_VALUE_{index}"] = value
    return environment


# Expected outcomes are Git 2.56's, measured once against `git config --list`
# during BL-206 AP-A1 (the mirror is Git's rule, not a stricter one).
CASES = [
    ("nothing declared", {}, []),
    ("orphan index without count", {"GIT_CONFIG_KEY_0": "bad", "GIT_CONFIG_VALUE_0": VALUE}, []),
    ("empty count is zero", _git(""), []),
    ("zero", _git("0"), []),
    ("minus zero", _git("-0"), []),
    ("leading space and sign", _git(" +1", (KEY, VALUE)), []),
    ("leading zero", _git("01", (KEY, VALUE)), []),
    ("empty value is legitimate", _git("2", (KEY, ""), ("core.autocrlf", VALUE)), []),
    ("index beyond count ignored", {**_git("1", (KEY, VALUE)), "GIT_CONFIG_KEY_1": "bad"}, []),
    ("section-less leading dot", _git("1", (".a.b", VALUE)), []),
    ("trailing space", _git("1 ", (KEY, VALUE)), ["GIT_CONFIG_COUNT: bogus count"]),
    ("blank", _git(" "), ["GIT_CONFIG_COUNT: bogus count"]),
    ("hex", _git("0x1"), ["GIT_CONFIG_COUNT: bogus count"]),
    ("negative", _git("-1"), ["GIT_CONFIG_COUNT: too many entries (negative count)"]),
    ("above INT_MAX", _git("2147483648"), ["GIT_CONFIG_COUNT: too many entries (above INT_MAX)"]),
    ("overflow", _git("9" * 25), ["GIT_CONFIG_COUNT: too many entries (above INT_MAX)"]),
    ("missing key", _git("1", (None, VALUE)), ["GIT_CONFIG_KEY_0: missing (index 0 of 1)"]),
    ("missing value", _git("1", (KEY, None)), ["GIT_CONFIG_VALUE_0: missing (index 0 of 1)"]),
    ("first missing index stops", _git("2147483647", (KEY, VALUE)),
     ["GIT_CONFIG_KEY_1: missing (index 1 of 2147483647)",
      "GIT_CONFIG_VALUE_1: missing (index 1 of 2147483647)"]),
    ("empty key", _git("1", ("", VALUE)), ["GIT_CONFIG_KEY_0: empty key"]),
    ("no section", _git("1", ("ab", VALUE)), ["GIT_CONFIG_KEY_0: key has no section"]),
    ("dot first", _git("1", (".b", VALUE)), ["GIT_CONFIG_KEY_0: key has no section"]),
    ("no variable name", _git("1", ("a.", VALUE)), ["GIT_CONFIG_KEY_0: key has no variable name"]),
    ("name starts with digit", _git("1", ("a.1b", VALUE)), ["GIT_CONFIG_KEY_0: invalid key character"]),
    ("underscore in section", _git("1", ("a_b.c", VALUE)), ["GIT_CONFIG_KEY_0: invalid key character"]),
    ("underscore in name", _git("1", ("a.b_c", VALUE)), ["GIT_CONFIG_KEY_0: invalid key character"]),
    ("non-ASCII section", _git("1", ("ä.b", VALUE)), ["GIT_CONFIG_KEY_0: invalid key character"]),
    ("newline in subsection", _git("1", ("a.s\nb.c", VALUE)), ["GIT_CONFIG_KEY_0: newline in key subsection"]),
    ("every bad index named", _git("2", ("ab", VALUE), ("a.", VALUE)),
     ["GIT_CONFIG_KEY_0: key has no section", "GIT_CONFIG_KEY_1: key has no variable name"]),
    *[(f"{name} set", {name: VALUE}, [f"{name}: instance/root variable is set"]) for name in INSTANCE_VARIABLES],
    ("instance variable set empty", {"GEPETTO_ROOT": ""}, ["GEPETTO_ROOT: instance/root variable is set"]),
    ("both classes together", {"OS_ORGANISM_ROOT": VALUE, **_git("x")},
     ["OS_ORGANISM_ROOT: instance/root variable is set", "GIT_CONFIG_COUNT: bogus count"]),
]
if os.name == "nt":
    # Git's getenv() is case-insensitive here, and so is the admission.
    CASES.append(("lower-case spelling on Windows", {"gepetto_root": VALUE, **_git("1", (KEY, None))},
                  ["GEPETTO_ROOT: instance/root variable is set",
                   "GIT_CONFIG_VALUE_0: missing (index 0 of 1)"]))


@pytest.mark.parametrize("environ, expected", [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_the_admission_is_gits_rule_and_never_repairs(environ, expected):
    before = dict(environ)
    assert list(gate_environment_refusals(environ)) == expected
    if not expected:
        assert admit_gate_environment("table", environ) is None
    else:
        with pytest.raises(ContractError) as refused:
            admit_gate_environment("table", environ)
        message = str(refused.value)
        assert message.startswith("GATE_ENVIRONMENT_REFUSED (table): ")
        assert all(problem in message for problem in expected)
        assert VALUE not in message and KEY not in message
    assert environ == before


# --- each entry point refuses, in a child that alone carries the variables ---

_CATALOG = """
import sys
from pathlib import Path
from os_devinfra.quality import ContractError, ExecutionContext, PrivilegeLevel
from os_devinfra.quality.catalog import candidate_catalog
root = Path(sys.argv[1])
context = ExecutionContext(lane_id="1", worktree_identity=str(root), privilege=PrivilegeLevel.STANDARD,
                           interpreter_identity=f"{sys.executable}|3.14", execution_owner="EX",
                           serialized=False, target_identity=None)
try:
    candidate_catalog(context, root, Path(sys.executable))
except ContractError as error:
    print(error); raise SystemExit(2)
"""
_CONSUMERS = """
import sys
from pathlib import Path
from os_devinfra.quality import ContractError
from os_devinfra.quality.consumer_nodes import collect_consumers
try:
    collect_consumers(Path(sys.argv[1]), Path(sys.executable), ["tests/test_x.py"])
except ContractError as error:
    print(error); raise SystemExit(2)
"""


def _entry_argv(entry, product, output):
    # The product root does not exist: an entry that admitted late would refuse
    # for that instead, under another name.
    if entry == "plan_catalog":
        return [sys.executable, "-B", "-c", _CATALOG, str(product)], "candidate inventory"
    if entry == "plan_consumers":
        return [sys.executable, "-B", "-c", _CONSUMERS, str(product)], "consumer collection"
    if entry == "t1_t2":
        return [sys.executable, "-B", "-m", "os_devinfra.quality.execution",
                "--plan", str(product / "plan.json"), "--gate", "T1", "--batch", "batch:x",
                "--lane-root", str(product), "--lane", "1", "--canonical-python", sys.executable,
                "--powershell", "pwsh.exe", "--privilege", "standard", "--execution-owner", "EX",
                "--serialized", "false", "--output", str(output)], "T1 batch"
    return [sys.executable, "-B", "-m", "os_devinfra.quality.integration", "execute",
            "--repo-root", str(product), "--candidate", "0" * 64, "--execution-owner", "EX",
            "--policy", "off", "--plan", str(product / "plan.json"), "--batch", "batch:x",
            "--powershell", "pwsh.exe", "--output", str(output)], "T3 execute"


@pytest.mark.parametrize("variables, named", [
    ({"OS_ORGANISM_INSTANCE_DIR": VALUE}, "OS_ORGANISM_INSTANCE_DIR: instance/root variable is set"),
    (_git("2", (KEY, VALUE)), "GIT_CONFIG_KEY_1: missing (index 1 of 2)"),
], ids=["instance_variable", "malformed_git_config"])
@pytest.mark.parametrize("entry", ["plan_catalog", "plan_consumers", "t1_t2", "t3"])
def test_every_entry_point_refuses_before_it_collects_or_launches(tmp_path, entry, variables, named):
    output = tmp_path / "receipt.json"
    argv, label = _entry_argv(entry, tmp_path / "absent-product", output)
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() not in INSTANCE_VARIABLES and not key.upper().startswith("GIT_CONFIG_")}
    environment.update(variables, PYTHONPATH=str(REPO))
    result = subprocess.run(argv, cwd=REPO, env=environment, capture_output=True, text=True, timeout=120)
    text = result.stdout + result.stderr
    assert result.returncode == 2, text
    assert f"GATE_ENVIRONMENT_REFUSED ({label}): " in text and named in text
    assert VALUE not in text and KEY not in text
    if entry in ("t1_t2", "t3"):
        assert "RESULT=BLOCKED" in result.stdout and "RECEIPT_PATH=\n" in result.stdout
    assert not output.exists()
