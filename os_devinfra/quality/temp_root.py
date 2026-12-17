"""The one temp root for the gate and support data DevInfra keeps (BL-203).

RULE, in this order, and nowhere else: an explicit call argument (a caller's
`state_temp_base`, the wrapper's `-BasetempRoot`), else the environment variable
`OS_DEVINFRA_TEMP_ROOT`, else the system temp directory
(`tempfile.gettempdir()`). `tools/lane-exec.ps1` (`Resolve-DevInfraTempRoot`)
applies the same rule to its own basetemps; its Python children resolve here,
from the environment they inherit, so both halves land on the same root.

An explicit argument governs the CALL it is given to: an executor entry point
decorated with `binds_temp_root` resolves once, at entry, and pins the result
for its duration, so the bracket, the node trace, the T3 basetemp and the
basetemp refusal all see that one root. Its children receive the
trace and basetemp paths on their command line. Retirement after publication
(`retire_node_trace`, `retire_t3_basetemp`) runs in the CLI after the call and
re-resolves; the CLI never passes `state_temp_base`, so that is the same root.
`state_temp_base` itself is a library seam with no production caller.

A T3 path is derived from this root AND the T3 run bound beside it
(`pinned_t3_run`, BL-206 AP-A3): the `integration` CLI binds the invocation's own
run id and pins the root once, around every T3 producer and consumer of the
invocation -- the claim, the executor, the bracket, progress, coverage, the
timing fold and both retirements. Without a bound run a T3 path is refused.

Everything below the root is the tool's own: `gepetto-node-trace` (T1/T2 node
traces), `gepetto-t3` (T3 basetemps and T3 node traces, by run) and the
wrapper's `pytest-*-lane-*` leaves, each separated by lane, gate, run and
privilege. The root itself is
never a basetemp and is never removed recursively. Process-private scratch that
is deleted on exit -- the provider output spool (`execution.py`, kept off the
watched roots on purpose), the consumer collection directories -- and the
stdlib-only `test_justification` package still use the system temp.

A CONFIGURED value -- the variable, or an explicit argument -- is admitted only
when it is non-empty, absolute, an existing directory, and outside every Git
checkout (a Product lane is a worktree, DevInfra is a checkout, an export lives
under `.git`) and outside the DevInfra tool root. Anything else is refused with
one line before a single write or delete, because a gate that writes its traces
or its timing store into a worktree changes that worktree's source identity
mid-run. The system temp fallback is the platform's answer and is taken as is:
the self-tests redirect it into their own basetemp, which may lie inside this
checkout, and that redirect is what keeps them off the real root.

Windows `TEMP`/`TMP` are never changed by any of this.
"""

from __future__ import annotations

import functools
import os
import re
import tempfile
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import ParamSpec, TypeVar, cast

from .identity import ContractError

#: The one DevInfra temp-root setting. Read by `resolve_temp_root` only.
TEMP_ROOT_ENV = "OS_DEVINFRA_TEMP_ROOT"
#: The DevInfra tool root (checkout or verified export) this module runs from.
TOOL_ROOT = Path(__file__).resolve().parents[2]
_GIT_ENTRY = ".git"
#: The root pinned by the innermost `binds_temp_root` call in this process.
#: A list, not a context variable: worker threads started inside the call must
#: see the same root as the thread that resolved it.
_PINNED: list[Path] = []
#: BL-206 AP-A3 (WO-206-A3b3). The T3 run bound by the innermost `pinned_t3_run`,
#: beside the pinned root: every T3 path is derived from the pair, never from
#: the plan alone. A list for the reason `_PINNED` is one.
_T3_RUNS: list[str] = []
#: A controller run id (`dev-lanes.ps1` InvocationRunId, `execution.mint_run_id`).
T3_RUN_ID = re.compile(r"run:([0-9a-f]{32})")
#: Hex digits of the run id that name a T3 path: as many as the plan digest's
#: share of the earlier name, so no path grows. 64 random bits per run; a
#: collision is refused by the path's claim (`t3_cleanup.produce`), never shared.
T3_RUN_TOKEN_LENGTH = 16
_P = ParamSpec("_P")
_R = TypeVar("_R")


def _refuse(origin: str, value: str, reason: str) -> ContractError:
    return ContractError(f"TEMP_ROOT_REFUSED: {origin} '{value}' {reason}")


def _inside_checkout(resolved: Path) -> str:
    """Why `resolved` lies inside a checkout, or '' when it does not."""
    if resolved == TOOL_ROOT or TOOL_ROOT in resolved.parents:
        return "lies inside the DevInfra tool root"
    if any(part.lower() == _GIT_ENTRY for part in resolved.parts):
        return "lies inside a .git directory"
    for candidate in (resolved, *resolved.parents):
        if (candidate / _GIT_ENTRY).exists():
            return f"lies inside the Git checkout '{candidate}'"
    return ""


def admit_temp_root(value: str | os.PathLike[str], *, origin: str) -> Path:
    """A configured temp root, admitted or refused with one line."""
    text = os.fspath(value).strip()
    if not text:
        raise _refuse(origin, text, "is empty")
    # No `~` expansion: the wrapper's restatement has none, so neither does this.
    path = Path(text)
    if not path.is_absolute():
        raise _refuse(origin, text, "is not an absolute path")
    if not path.is_dir():
        raise _refuse(origin, text, "is not an existing directory")
    admitted = Path(os.path.abspath(path))
    # Both spellings: the one every consumer joins below (what the wrapper
    # checks too), and the link-resolved one, so a junction cannot smuggle a
    # worktree past the check.
    for candidate in dict.fromkeys((admitted, path.resolve())):
        reason = _inside_checkout(candidate)
        if reason:
            raise _refuse(origin, text, reason)
    return admitted


def resolve_temp_root(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Explicit argument, else `OS_DEVINFRA_TEMP_ROOT`, else system temp.

    A variable that is present but empty is a configuration error, not an
    absent setting: it is refused like any other invalid value. It is checked
    even when an explicit argument wins, because the children a call starts
    inherit the environment and resolve from it (the wrapper does the same).
    """
    if explicit is not None:
        admitted = admit_temp_root(explicit, origin="explicit temp root")
        configured = os.environ.get(TEMP_ROOT_ENV)
        if configured is not None:
            _ = admit_temp_root(configured, origin=TEMP_ROOT_ENV)
        return admitted
    if _PINNED:
        return _PINNED[-1]
    configured = os.environ.get(TEMP_ROOT_ENV)
    if configured is not None:
        return admit_temp_root(configured, origin=TEMP_ROOT_ENV)
    return Path(os.path.abspath(tempfile.gettempdir()))


@contextmanager
def pinned_temp_root(root: Path) -> Generator[Path]:
    """`resolve_temp_root()` answers `root` until the block ends."""
    _PINNED.append(root)
    try:
        yield root
    finally:
        _ = _PINNED.pop()


@contextmanager
def pinned_t3_run(run_id: str) -> Generator[str]:
    """`t3_run_token()` answers this run until the block ends.

    Refused, before anything is derived, for anything but a controller run id,
    and for a different run inside a block that already binds one.
    """
    if not T3_RUN_ID.fullmatch(run_id or ""):
        raise ContractError(f"T3_RUN_BINDING_REFUSED: {run_id!r} is not a controller run id")
    if _T3_RUNS and _T3_RUNS[-1] != run_id:
        raise ContractError(
            f"T3_RUN_BINDING_REFUSED: run {run_id} inside the binding of run {_T3_RUNS[-1]}")
    _T3_RUNS.append(run_id)
    try:
        yield run_id
    finally:
        _ = _T3_RUNS.pop()


def t3_run_token() -> str:
    """The bound run's path token; a T3 path without a bound run is refused."""
    if not _T3_RUNS:
        raise ContractError(
            "T3_RUN_BINDING_REQUIRED: a T3 path is derived only under a bound run "
            "(pinned_t3_run); there is no plan-only name")
    match = T3_RUN_ID.fullmatch(_T3_RUNS[-1])
    assert match is not None
    return match.group(1)[:T3_RUN_TOKEN_LENGTH]


def binds_temp_root(function: Callable[_P, _R]) -> Callable[_P, _R]:
    """Resolve the root from the call's `state_temp_base` once, at entry -- an
    invalid one is refused before the body writes anything -- and pin it."""

    @functools.wraps(function)
    def bound(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        explicit = cast("str | os.PathLike[str] | None", kwargs.get("state_temp_base"))
        with pinned_temp_root(resolve_temp_root(explicit)):
            return function(*args, **kwargs)

    return bound


def binds_t3_run(function: Callable[_P, _R]) -> Callable[_P, _R]:
    """Bind the call's `run_id` for its duration (`pinned_t3_run`); refused, before
    the body runs, without a controller run id."""

    @functools.wraps(function)
    def bound(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with pinned_t3_run(cast("str", kwargs.get("run_id") or "")):
            return function(*args, **kwargs)

    return bound
