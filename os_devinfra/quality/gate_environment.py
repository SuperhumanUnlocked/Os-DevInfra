"""Gate environment admission (BL-206 AP-A1): refuse, never repair.

No launcher builds a clean environment. Every child the quality engine starts
-- inventory and consumer collection, the T1/T2 provider, the T3 provider --
copies the caller's environment and drops a short deny-list
(`member_coverage.provider_environment`, `consumer_nodes._environment`). What
the caller carries therefore reaches Product code, and two things in it change
what that code does:

- an instance or root variable (`INSTANCE_VARIABLES`) points Product code at a
  real installation's state instead of the lane's own, so a gate run could read
  or write productive data;
- a malformed `GIT_CONFIG_COUNT` / `GIT_CONFIG_KEY_<n>` / `GIT_CONFIG_VALUE_<n>`
  set makes every Git invocation in the run die with "unable to parse
  command-line config", which surfaces as unrelated test failures or as a
  refusal attributed to the wrong cause.

`admit_gate_environment` is the one admission. Each entry point calls it before
anything else: plan time (`consumer_nodes.collect_inventory`,
`collect_consumers`, so every catalog build and every collection), T1/T2
(`execution._cli`) and T3 (`integration._cli`). `tools/lane-exec.ps1`
restates it for T0 only, beside its `PYTEST_ADDOPTS` refusal, because a T0
command runs no admitting interpreter. Nothing is scrubbed or repaired: the
caller clears the variable and re-runs.

The Git rule is Git's own (`config.c`, `git_config_from_env` and
`git_config_parse_key`), so a configuration Git accepts passes unchanged and
one Git refuses is refused here first:

- `GIT_CONFIG_COUNT` absent: nothing is declared. An orphan `GIT_CONFIG_KEY_<n>`
  is ignored, as Git ignores it.
- The count is `strtoul` base 10 with nothing after the digits: optional leading
  C whitespace, optional sign, digits. An empty string is 0. A trailing
  character is a bogus count; a value above `INT_MAX` (including any negative
  number but zero, which wraps) is too many entries. Leading zeros are
  nothing, however many: the digits are bounded before they are converted.
- Every index below the count needs both variables. A missing one is an error;
  an empty VALUE is legitimate (an empty value), an empty KEY is not.
- A key needs a section and a variable name around its last dot. The section
  (before the first dot) and the variable name (after the last dot) are ASCII
  alphanumerics or `-`, and the name starts with a letter. The subsection
  between them takes anything but a newline.

Diagnostics name variables and indices, never their values.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping

from .identity import ContractError

#: Variables that bind Product code to an installation. Any of them set --
#: even empty -- refuses the gate.
INSTANCE_VARIABLES = (
    "OS_ORGANISM_INSTANCE_DIR",
    "OS_ORGANISM_ROOT",
    "GEPETTO_INSTANCE_DIR",
    "GEPETTO_ROOT",
)

GIT_CONFIG_COUNT = "GIT_CONFIG_COUNT"
_INT_MAX = 2**31 - 1
# strtoul: leading isspace(), optional sign, digits; the whole string consumed.
_COUNT = re.compile(r"[ \t\n\v\f\r]*([+-]?)([0-9]+)\Z")
_KEYCHAR = re.compile(r"[A-Za-z0-9-]\Z")
#: What every refusal may claim at every entry point: the wrapper may already
#: have removed its basetemp leaf at T1/T2, so not "nothing changed". The
#: wrapper's T0 restatement prints the same sentence.
REFUSAL_REMEDY = (
    "No collection, provider or command was started; nothing is scrubbed or repaired."
    " Clear these variables, or correct the GIT_CONFIG_* set, and re-run."
)


def _normalized(environ: Mapping[str, str]) -> dict[str, str]:
    # Windows names are case-insensitive, and Git's getenv() reads them so.
    if os.name == "nt":
        return {key.upper(): value for key, value in environ.items()}
    return dict(environ)


def _count(raw: str) -> tuple[int | None, str]:
    if raw == "":
        return 0, ""
    match = _COUNT.match(raw)
    if match is None:
        return None, f"{GIT_CONFIG_COUNT}: bogus count"
    sign, digits = match.groups()
    # Bound before converting: int() refuses strings past CPython's digit
    # limit, and strtoul reads any run of leading zeros as nothing.
    significant = digits.lstrip("0")
    if sign == "-" and significant:
        return None, f"{GIT_CONFIG_COUNT}: too many entries (negative count)"
    if len(significant) > len(str(_INT_MAX)) or (significant and int(significant) > _INT_MAX):
        return None, f"{GIT_CONFIG_COUNT}: too many entries (above INT_MAX)"
    return int(significant or "0"), ""


def _key_problem(key: str) -> str:
    if key == "":
        return "empty key"
    last = key.rfind(".")
    if last <= 0:
        return "key has no section"
    if last == len(key) - 1:
        return "key has no variable name"
    dot = False
    for index, char in enumerate(key):
        if char == ".":
            dot = True
        if not dot or index > last:
            # _KEYCHAR is ASCII-only, so isalpha() below sees ASCII only.
            if not _KEYCHAR.match(char) or (index == last + 1 and not char.isalpha()):
                return "invalid key character"
        elif char == "\n":
            return "newline in key subsection"
    return ""


def git_config_refusals(environ: Mapping[str, str]) -> tuple[str, ...]:
    """Git's own validation of the declared GIT_CONFIG_* set, as named problems."""
    environment = _normalized(environ)
    if GIT_CONFIG_COUNT not in environment:
        return ()
    count, problem = _count(environment[GIT_CONFIG_COUNT])
    if count is None:
        return (problem,)
    problems = []
    for index in range(count):
        key_name, value_name = f"GIT_CONFIG_KEY_{index}", f"GIT_CONFIG_VALUE_{index}"
        missing = [name for name in (key_name, value_name) if name not in environment]
        if missing:
            # Git stops at the first missing index; so does this, which also
            # keeps a huge declared count from being walked.
            problems.extend(f"{name}: missing (index {index} of {count})" for name in missing)
            break
        problem = _key_problem(environment[key_name])
        if problem:
            problems.append(f"{key_name}: {problem}")
    return tuple(problems)


def gate_environment_refusals(environ: Mapping[str, str]) -> tuple[str, ...]:
    """Every reason `environ` cannot carry a gate run; empty when admitted."""
    environment = _normalized(environ)
    problems = [f"{name}: instance/root variable is set" for name in INSTANCE_VARIABLES
                if name in environment]
    problems.extend(git_config_refusals(environment))
    return tuple(problems)


def admit_gate_environment(entry: str, environ: Mapping[str, str] | None = None) -> None:
    """Refuse a gate whose environment would mislead the Product code it runs.

    `entry` names the refusing entry point in the message. Raises
    `ContractError` (a BLOCKED refusal, exit 2, no receipt, at every CLI)
    before its caller starts a collection, provider or command.
    """
    problems = gate_environment_refusals(os.environ if environ is None else environ)
    if problems:
        raise ContractError(
            f"GATE_ENVIRONMENT_REFUSED ({entry}): " + "; ".join(problems) + ". " + REFUSAL_REMEDY
        )


def _cli(argv: list[str] | None = None) -> int:
    """`python -m os_devinfra.quality.gate_environment --entry <name>`.

    For a caller that runs no admitting interpreter of its own before it changes
    anything: the controller's `prepare` / `integrate start` (BL-206 AP-A3), so a
    refused environment stops them before the fetch. Silent and 0 when admitted;
    the one refusal line and 2 otherwise.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Gate environment admission.")
    parser.add_argument("--entry", required=True)
    arguments = parser.parse_args(argv)
    try:
        admit_gate_environment(arguments.entry)
    except ContractError as error:
        print(str(error))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
