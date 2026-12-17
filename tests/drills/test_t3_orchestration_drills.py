"""Real disposable Git/controller/provider orchestration drills.

The elevated receipt is synthetic. The printed handoff runs in a real STANDARD
shell and must refuse ELEVATED execution; no elevated-token proof is claimed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    DEFAULT_BRANCH,
    PWSH,
    DrillRepo,
    build_drill_repo,
    requires_git,
    requires_powershell,
)
from tests.drills.drill_harness import (
    output as _output,
)
from tests.drills.drill_harness import (
    read_state as _state,
)
from tests.drills.drill_harness import (
    result_block as _result_block,
)

# Real controller/Git boundaries; the elevated receipt remains a stand-in.
pytestmark = [pytest.mark.process, requires_git, requires_powershell]

EXIT_OK = 0
# One code per D8 verdict; the refusal names are call-site intent.
EXIT_BLOCKED = 2
EXIT_ILLEGAL = 2

TARGET = "Lane1_Feature_BL999_Drill_Target"
RETURN_BRANCH = "Lane1_Feature_BL998_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"
OWNER = "EX1"

# A path whose Family has complete triggers and no elevated member, so the plan
# it derives carries exactly one STANDARD batch: the case where the whole ladder
# runs in one invocation because there is nothing to hand off.
MAPPED_SURFACE = "os_organism/E3/devtools/provenance.py"
# Anything the catalog does not map broadens to the GLOBAL fallback, which does
# pull in the one elevated member -- the case the handoff exists for.
UNMAPPED_SURFACE = "unmapped-lane-change.txt"


# --- shared plumbing -------------------------------------------------------

def _lane(tmp_path: Path, surface: str, *, name: str = "work") -> DrillRepo:
    repo = build_drill_repo(tmp_path, name=name, commits=2)
    repo.mirror_lane_root(provider_stub=True, orchestration_catalog=True)
    base = repo.sha(f"refs/remotes/{ORIGIN_MASTER}")
    repo.git(repo.root, "switch", "-c", TARGET, "--no-track", base)
    _touch(repo, surface)
    repo.commit("lane work")
    repo.git(repo.root, "push", "-u", "origin", TARGET)
    repo.git(repo.root, "switch", "-c", RETURN_BRANCH, "--no-track", base)
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    return repo


def _touch(repo: DrillRepo, surface: str) -> None:
    """Append to a mirrored file, or create one, so the changed path is `surface`."""
    target = repo.root / surface
    if target.is_file():
        target.write_text(
            target.read_text(encoding="utf-8") + "\n# drill touch\n", encoding="utf-8"
        )
    else:
        repo.write(surface, "lane work\n")


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A lane whose plan carries a STANDARD and an ELEVATED batch."""
    return _lane(tmp_path, UNMAPPED_SURFACE)


@pytest.fixture
def standard_lane(tmp_path: Path) -> DrillRepo:
    """A lane whose plan carries nothing this shell may not run."""
    return _lane(tmp_path, MAPPED_SURFACE)


def _start(repo: DrillRepo, *, branch: str = TARGET, output_root: str = "payload"):
    """`integrate start`, given only what a first invocation cannot already know."""
    return repo.run_dev_lanes(
        "integrate", "start", "-Branch", branch,
        "-OutputRoot", str(repo.base / output_root),
        "-ExecutionOwner", OWNER,
        "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"),
    )


def _continue(repo: DrillRepo, *extra: str):
    return repo.run_dev_lanes(
        "integrate", "continue", "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"), *extra
    )


def _publication_refs(repo: DrillRepo) -> tuple[str, str]:
    """Observe actual branch/tag publication, excluding fetch/control bookkeeping."""
    return tuple(repo.out(path, "for-each-ref", "--format=%(refname) %(objectname)",
                          "refs/heads", "refs/tags")
                 for path in (repo.root, repo.origin))


def _batches(repo: DrillRepo, privilege: str) -> tuple[dict, ...]:
    return tuple(
        batch for batch in repo.plan_batches() if batch["privilege"] == privilege
    )


def _handoff_command(result) -> str:
    lines = [
        line for line in result.stdout.splitlines()
        if line.startswith("ELEVATED_COMMAND=")
    ]
    assert len(lines) == 1, f"expected exactly one handoff line, saw {lines}"
    return lines[0].partition("=")[2].strip()


def _run_out_of_band(repo: DrillRepo, command: str):
    """Run a printed command line in a fresh shell, verbatim.

    Out of band in the sense that matters: a different process, started outside
    the run, given nothing but the line the run printed -- no PYTHONPATH, no
    working directory inside the lane, no arguments this side composed.
    """
    environment = repo.env
    environment.pop("PYTHONPATH", None)
    return subprocess.run(
        [str(PWSH), "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True, text=True, cwd=str(repo.base), env=environment, check=False,
    )


# --- (a) a plan this shell can finish alone -------------------------------

def test_a_standard_only_plan_runs_start_to_verified_in_one_invocation(standard_lane: DrillRepo) -> None:
    """Real standard execution, evidence isolation, refusal and operator publication."""
    repo = standard_lane
    refs = _publication_refs(repo)
    return_tip = repo.sha(f"refs/heads/{RETURN_BRANCH}")
    result = _start(repo)
    assert result.returncode == EXIT_OK, _output(result)
    state = _state(repo)
    assert state["phase"] == "VERIFIED"
    assert not _batches(repo, "elevated") and "ELEVATED_COMMAND=" not in result.stdout
    # E1: each batch ran on one decision - here the floor, as there is no history.
    assert ("timeout decision: provider bound 3600 s (floor 3600 s (no comparable history)); "
            "child bound 4500 s") in result.stdout, result.stdout
    assert _result_block(result) == {
        "RESULT": "PASS", "EXIT_CODE": str(EXIT_OK), "RUN_ID": state["run_id"],
        "RECEIPT_PATH": str(repo.bundle_path()),
    }
    produced = [Path(state["integrate"]["plan"]["path"]), repo.bundle_path(),
                *(repo.receipt_path(str(b["id"])) for b in repo.plan_batches())]
    for path in produced:
        assert path.is_file() and (repo.base / "payload") in path.parents
        assert repo.root not in path.parents
    assert _publication_refs(repo) == refs
    late = _continue(repo)
    assert _result_block(late)["RESULT"] == "BLOCKED" and "illegal phase" in _output(late)
    missing = repo.run_dev_lanes("integrate", "elevated")
    assert _result_block(missing)["RESULT"] == "BLOCKED" and "requires -RunId" in _output(missing)
    second = _start(repo, output_root="payload-2")
    assert _result_block(second)["RESULT"] == "BLOCKED"
    assert "requires IDLE" in _output(second)
    assert _state(repo) == state
    merge = _operator_tail(repo)
    released = repo.run_dev_lanes("release")
    assert released.returncode == EXIT_OK, _output(released)
    assert repo.checked_out == RETURN_BRANCH and _master_occupant(repo) is None
    assert _state(repo) is None
    assert "RETURN_SYNC: REQUIRED" in _output(released)
    assert repo.sha(f"refs/heads/{RETURN_BRANCH}") == return_tip
    assert repo.sha(DEFAULT_BRANCH) == merge


def _accelerated_timeouts(overhead: float) -> str:
    return "".join(
        f'\n_TIMEOUTS["{site}"] = TimeoutRule("{site}", {floor}, {multiplier}, "drill")'
        for site, floor, multiplier in (
            ("provider:pytest-family", 1.0, 3.0), ("provider:full_pytest", 1.0, 3.0),
            ("provider:node_test", 1.0, 3.0), ("provider:powershell_smoke", 1.0, 3.0),
            ("batch:child_overhead", overhead, 0.0),
        )
    ) + "\n"


# Where the disposable export hangs its executor: before anything is launched,
# or after the receipt is published but before the executor exits (X-7f F2).
_HANGS = {
    "before-launch": ("os_devinfra/quality/catalog.py", 3.0, (
        "\n_drill_candidate_catalog = candidate_catalog\n"
        "def candidate_catalog(required_context, *candidate):\n"
        "    import sys, time\n"
        "    if 'execute' in sys.argv:\n"
        "        time.sleep(120)\n"
        "    return _drill_candidate_catalog(required_context, *candidate)\n"
    )),
    "after-publication": ("os_devinfra/quality/integration.py", 40.0, (
        "\n_drill_publish_receipt = _publish_receipt\n"
        "def _publish_receipt(*args, **kwargs):\n"
        "    import time\n"
        "    _drill_publish_receipt(*args, **kwargs)\n"
        "    time.sleep(120)\n"
    )),
}


def _activate_hanging_export(repo: DrillRepo, tmp_path: Path, hang: str) -> int:
    """Activate a disposable export whose executor hangs at `hang`; return the
    child bound its timeout decision will carry."""
    import shutil

    from os_devinfra import revisions
    from tests import process_support

    hung_file, overhead, hang_text = _HANGS[hang]
    source = tmp_path / "accelerated-export"
    shutil.copytree(process_support._ORCHESTRATION_SOURCE, source)
    for relative, text in (("os_devinfra/quality/execution.py", _accelerated_timeouts(overhead)),
                           (hung_file, hang_text)):
        with (source / relative).open("a", encoding="utf-8") as stream:
            stream.write(text)
    env = process_support.fixture_git_env(tmp_path / "git-config")
    for args in (("add", "-A"), ("-c", "core.hooksPath=NUL", "commit", "-qm", "accelerated drill export")):
        subprocess.run(["git", "-C", str(source), *args], check=True, capture_output=True, env=env)
    sha = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True, env=env).stdout.strip()
    revisions.activate(repo.root, sha, source_root=source, pl=True)
    return int(1 + overhead)


def _verify(repo: DrillRepo):
    return repo.run_dev_lanes(
        "verify", "-EvidenceBundlePath", str(repo.base / "payload" / "any-bundle.json"),
        "-ExecutionOwner", OWNER, "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"),
    )


@pytest.mark.parametrize("hang", sorted(_HANGS))
def test_a_t3_batch_past_its_decided_child_bound_is_killed_and_left_to_rerun(
    standard_lane: DrillRepo, tmp_path: Path, hang: str,
) -> None:
    """E1 at the controller: the executor outlives the child bound of its own
    decision (tables shrunk to seconds in a disposable export). It is killed
    with its tree, no receipt is credited, the run stays INTEGRATING, and the
    batch runs again on `continue` instead of being skipped as done -- also when
    the executor had already published its receipt before the kill (X-7f F2):
    that file is set aside, never reused."""
    repo = standard_lane
    child_bound = _activate_hanging_export(repo, tmp_path, hang)

    set_aside: list[Path] = []
    for attempt in (_start(repo), _continue(repo)):
        text = _output(attempt)
        assert _result_block(attempt)["RESULT"] == "BLOCKED", text
        assert ("timeout decision: provider bound 1 s (floor 1 s (no comparable history)); "
                f"child bound {child_bound} s") in text, text
        assert f"exceeded its decided child bound {child_bound} s ('python-t3-batch')" in text, text
        assert "executor killed, no receipt" in text and "Run stays at INTEGRATING" in text
        assert "already receipted" not in text, "a killed batch was skipped as done"
        state = _state(repo)
        assert state["phase"] == "INTEGRATING"
        # The first batch is killed and the controller stops there: none is credited.
        failed = [b for b in repo.plan_batches() if b["status"] == "FAIL"]
        assert len(failed) == 1 and failed[0]["receipt"] == ""
        assert not any(repo.receipt_path(str(b["id"])).exists() for b in repo.plan_batches())
        receipt = repo.receipt_path(str(failed[0]["id"]))
        set_aside = sorted(receipt.parent.glob(receipt.name + ".watchdog-killed-*"))
        if hang == "after-publication":
            assert "set aside as" in text, text
        else:
            assert not set_aside and "set aside as" not in text
    # One receipt per killed invocation was published, and each was set aside.
    assert len(set_aside) == (2 if hang == "after-publication" else 0)


def test_a_killed_receipt_that_cannot_be_set_aside_is_refused_not_reused(
    standard_lane: DrillRepo, tmp_path: Path,
) -> None:
    """X-7f F2, failure path: the executor publishes its receipt and hangs; the
    drill holds that file open, so the controller's move-aside after the
    watchdog kill fails. The recorded FAIL status then keeps the file out of
    every consumer: `continue` neither skips the batch as receipted nor
    overwrites the file, and verify refuses - nothing reuses it."""
    import time

    from tests.drills.drill_harness import RECEIPT_NAME_PREFIX

    repo = standard_lane
    child_bound = _activate_hanging_export(repo, tmp_path, "after-publication")
    argv, env = repo._dev_lanes_invocation(
        "integrate", "start", "-Branch", TARGET, "-OutputRoot", str(repo.base / "payload"),
        "-ExecutionOwner", OWNER, "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"),
    )
    started = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               cwd=str(repo.root), env=env)
    payload = repo.base / "payload"

    def run_directories() -> list[Path]:
        # The payload convention (D3): <OutputRoot>/<run-id>/ holds the run's plan,
        # receipts and bundle. Only those two known levels are listed.
        return sorted(path for path in payload.iterdir() if path.is_dir()) if payload.is_dir() else []

    holder = None
    deadline = time.monotonic() + 240
    try:
        while holder is None and started.poll() is None and time.monotonic() < deadline:
            published = [path for run in run_directories()
                         for path in sorted(run.glob(RECEIPT_NAME_PREFIX + "*.json"))
                         if not path.name.endswith(".timing.json")]
            if published:
                # Python's open() shares read/write but not delete: the rename fails.
                holder = published[0].open("rb")
            else:
                time.sleep(0.05)
        text, _ = started.communicate(timeout=300)
    finally:
        if holder is not None:
            holder.close()
        if started.poll() is None:
            started.kill()
    assert holder is not None, ("the executor never published its receipt", text,
                                [(str(run), sorted(path.name for path in run.iterdir()))
                                 for run in run_directories()])
    assert f"exceeded its decided child bound {child_bound} s" in text, text
    assert "could not be set aside" in text, text
    assert "the file at its receipt path is refused, not reused" in text, text
    (failed,) = [b for b in repo.plan_batches() if b["status"] == "FAIL"]
    receipt = repo.receipt_path(str(failed["id"]))
    assert receipt.is_file(), "the move-aside failed, so the file is still at the path"
    held_bytes = receipt.read_bytes()

    again = _continue(repo)
    text = _output(again)
    assert _result_block(again)["RESULT"] == "BLOCKED", text
    assert "already receipted" not in text, "the invalidated receipt was consumed"
    assert "a file already sits at batch" in text and "that file is not its evidence" in text, text
    assert "executor killed" not in text and "nothing was executed" in text, text
    assert _state(repo)["phase"] == "INTEGRATING"
    assert [b["status"] for b in repo.plan_batches() if b["id"] == failed["id"]] == ["FAIL"]
    assert receipt.read_bytes() == held_bytes and not repo.bundle_path().exists()

    refused = _verify(repo)
    assert _result_block(refused)["RESULT"] == "BLOCKED", _output(refused)
    assert "are FAIL; no bundle can verify it" in _output(refused)


# --- WO-206-A3c: one batch loop per run --------------------------------------
_LOOP_LOCK = "gepetto-devinfra/t3-batch-loop.lock"
_LOOP_REFUSED = "another invocation is running the T3 batch loop of this repository's run"


def _activate_held_export(repo: DrillRepo, tmp_path: Path) -> tuple[Path, Path]:
    """Activate a disposable export whose executor stops before it launches
    anything for as long as the drill's hold file exists. It appends its pid to
    the returned marker, so the drill sees each executor that got that far."""
    import shutil

    from os_devinfra import revisions
    from tests import process_support

    hold, marker = tmp_path / "hold-executor", tmp_path / "executor-held"
    hold.write_text("held", encoding="utf-8")
    source = tmp_path / "held-export"
    shutil.copytree(process_support._ORCHESTRATION_SOURCE, source)
    with (source / "os_devinfra/quality/catalog.py").open("a", encoding="utf-8") as stream:
        stream.write(
            "\n_drill_candidate_catalog = candidate_catalog\n"
            "def candidate_catalog(required_context, *candidate):\n"
            "    import os, sys, time\n"
            "    if 'execute' in sys.argv:\n"
            f"        hold, marker = {str(hold)!r}, {str(marker)!r}\n"
            "        with open(marker, 'a', encoding='utf-8') as stream:\n"
            "            stream.write(f'{os.getpid()}\\n')\n"
            "        deadline = time.monotonic() + 300\n"
            "        while os.path.exists(hold) and time.monotonic() < deadline:\n"
            "            time.sleep(0.05)\n"
            "    return _drill_candidate_catalog(required_context, *candidate)\n"
        )
    env = process_support.fixture_git_env(tmp_path / "git-config")
    for args in (("add", "-A"), ("-c", "core.hooksPath=NUL", "commit", "-qm", "held drill export")):
        subprocess.run(["git", "-C", str(source), *args], check=True, capture_output=True, env=env)
    sha = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True, env=env).stdout.strip()
    revisions.activate(repo.root, sha, source_root=source, pl=True)
    return hold, marker


def _kill_tree(process: subprocess.Popen) -> None:
    """End the drill's own controller and its descendants, by the pid this drill
    started; the attempt job then ends the executor's members with it."""
    assert process.poll() is None, "the holder ended before the drill killed it"
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                   capture_output=True, check=False)
    process.wait(timeout=60)


def test_a_second_batch_loop_of_one_run_is_refused_until_the_holder_ends(
    standard_lane: DrillRepo, tmp_path: Path,
) -> None:
    """MUST 1 and MUST 5: while `integrate start` holds the batch loop of its run
    (its executor parked before launching anything), `integrate continue` is
    refused at once -- BLOCKED, no executor launched, the control state's bytes
    unchanged. Once the holder is killed the system has freed the lock, and the
    next `continue` enters the loop and finishes the run."""
    repo = standard_lane
    hold, marker = _activate_held_export(repo, tmp_path)
    lock = repo.common_dir / _LOOP_LOCK
    argv, env = repo._dev_lanes_invocation(
        "integrate", "start", "-Branch", TARGET, "-OutputRoot", str(repo.base / "payload"),
        "-ExecutionOwner", OWNER, "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"),
    )
    holder = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              cwd=str(repo.root), env=env)
    try:
        deadline = time.monotonic() + 240
        while not marker.exists() and holder.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists(), ("the first executor never reached its hold",
                                 holder.poll(), holder.stdout.read() if holder.poll() is not None else "")
        assert lock.is_file(), "the holder runs its batch loop without the lock"
        state_bytes = repo.control_state_path().read_bytes()
        executors = marker.read_text(encoding="utf-8").split()

        refused = _continue(repo)
        text = _output(refused)
        assert _result_block(refused)["RESULT"] == "BLOCKED", text
        assert refused.returncode == EXIT_BLOCKED, text
        assert _LOOP_REFUSED in text and "'integrate continue' launched nothing" in text, text
        assert f"pid={holder.pid}" in text and "command=integrate start" in text, text
        assert "The control state was not written" in text, text
        # Refused before the fetch and before any batch's timeout decision.
        assert "state-hash re-read" not in text and "timeout decision" not in text, text
        assert repo.control_state_path().read_bytes() == state_bytes
        assert marker.read_text(encoding="utf-8").split() == executors, "a second executor launched"

        _kill_tree(holder)
    finally:
        if holder.poll() is None:
            _kill_tree(holder)
        if holder.stdout is not None:
            holder.stdout.close()
    deadline = time.monotonic() + 10
    while lock.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not lock.exists(), "the killed holder's lock outlived it"
    assert repo.control_state_path().read_bytes() == state_bytes, "the kill changed the run"
    hold.unlink()

    proceeded = _continue(repo)
    text = _output(proceeded)
    assert _LOOP_REFUSED not in text, text
    assert proceeded.returncode == EXIT_OK, text
    assert _state(repo)["phase"] == "VERIFIED"
    assert set(marker.read_text(encoding="utf-8").split()) - set(executors), "nothing was executed"
    assert not lock.exists(), "the lock outlived the invocation that held it"


def test_a_failed_elevated_batch_receipt_is_not_received_by_continue_or_verify(
    lane: DrillRepo,
) -> None:
    """X-7f F2, elevated handoff: the elevated shell recorded its batch FAIL (a
    watchdog kill whose receipt could not be set aside) and a real receipt sits
    at the batch's path. The standard shell's `continue` must not receive it,
    must keep the FAIL, and must hand the batch off again; verify refuses."""
    started = _start(lane)
    assert started.returncode == EXIT_OK, _output(started)
    (elevated,) = _batches(lane, "elevated")
    lane.elevated_receipt(batch_id=str(elevated["id"]), execution_owner=OWNER,
                          canonical_python=lane.root / ".venv/Scripts/python.exe")
    assert lane.receipt_path(str(elevated["id"])).is_file()
    state_path = lane.control_state_path()
    state = json.loads(state_path.read_text(encoding="utf-8"))
    for batch in state["integrate"]["batches"]:
        if batch["id"] == elevated["id"]:
            batch["status"], batch["receipt"] = "FAIL", ""
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    resumed = _continue(lane)
    text = _output(resumed)
    assert [b["status"] for b in _batches(lane, "elevated")] == ["FAIL"], text
    assert "ELEVATED_COMMAND=" in resumed.stdout, "the FAIL batch is handed off again"
    assert not lane.bundle_path().exists(), "the FAIL batch's receipt was assembled"

    refused = _verify(lane)
    assert _result_block(refused)["RESULT"] == "BLOCKED", _output(refused)
    assert "are FAIL; no bundle can verify it" in _output(refused)


# --- (b) the D9 handoff ---------------------------------------------------


def test_the_printed_command_run_out_of_band_reaches_the_run_and_fails_closed(lane: DrillRepo) -> None:
    """A live handoff rejects wrong run/arguments/privilege without mutation."""
    started = _start(lane)
    assert started.returncode == EXIT_OK, _output(started)
    before, refs = _state(lane), lane.snapshot_refs()
    status = lane.run_dev_lanes("status")
    assert status.returncode == EXIT_OK and "INTEGRATING" in status.stdout
    assert "full_pytest standard PASS" in status.stdout
    assert "pytest_elevated elevated AWAITING_ELEVATED" in status.stdout
    wrong = lane.run_dev_lanes("integrate", "elevated", "-RunId", "run:" + "0" * 32,
                              "-CanonicalPython", str(lane.root / ".venv/Scripts/python.exe"))
    assert wrong.returncode == EXIT_BLOCKED and "-RunId does not name the run" in _output(wrong)
    assert _result_block(wrong)["RESULT"] == "BLOCKED"
    override = lane.run_dev_lanes("integrate", "continue", "-ExecutionOwner", "someone-else")
    assert override.returncode == EXIT_ILLEGAL
    assert "T3 evidence parameters are not valid" in _output(override)
    result = _run_out_of_band(lane, _handoff_command(started))
    text = _output(result)
    assert result.returncode != EXIT_OK, text
    assert "must run at ELEVATED privilege; this shell holds STANDARD" in text
    assert "does not count as evidence" in text
    block = _result_block(result)
    assert block["RESULT"] == "BLOCKED" and block["EXIT_CODE"] == str(EXIT_ILLEGAL)
    assert block["RUN_ID"] == before["run_id"]
    assert not lane.receipt_path(str(_batches(lane, "elevated")[0]["id"])).exists()
    assert _state(lane) == before and lane.snapshot_refs() == refs
    assert not lane.bundle_path().exists()


# --- (c) fail-closed ------------------------------------------------------


def test_a_hand_driven_prepare_run_is_never_offered_the_orchestrated_continuation(
    lane: DrillRepo,
) -> None:
    """`prepare` records no payload convention, so there are no receipts to find.
    Offering `integrate continue` there would promise files nobody wrote."""
    prepared = lane.run_dev_lanes(
        "prepare", "-Branch", TARGET,
        "-EvidencePlanPath", str(lane.base / "hand-driven-plan.json"),
        "-ExecutionOwner", OWNER,
        "-CanonicalPython", str(lane.root / ".venv/Scripts/python.exe"),
    )
    assert prepared.returncode == EXIT_OK, _output(prepared)

    result = _continue(lane)
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "continues a run opened by 'integrate start'" in text
    assert "was opened by 'prepare'" in text
    assert _result_block(result)["RESULT"] == "BLOCKED"

    recovered = lane.run_dev_lanes("recover", "lock")
    assert "-EvidenceBundlePath <the exact T3 bundle>" in _output(recovered)


# Parked abort and operator publication share one disposable setup.

PARK_RECORD = "gepetto-park-record.json"


def _operator_tail(repo: DrillRepo) -> str:
    """The human step between VERIFIED and release: the merge commit and the
    master push. The mirrored master guards are active and allow exactly this."""
    repo.git(repo.root, "commit", "--no-edit")
    repo.git(repo.root, "push", "origin", DEFAULT_BRANCH)
    return repo.sha("HEAD")


def _park_record(repo: DrillRepo) -> dict | None:
    path = Path(repo.out(repo.root, "rev-parse", "--absolute-git-dir")) / PARK_RECORD
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _master_occupant(repo: DrillRepo) -> str | None:
    current = None
    for line in repo.out(repo.root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            current = line[len("worktree "):]
        if line.strip() == f"branch refs/heads/{DEFAULT_BRANCH}":
            return current
    return None


def test_a_parked_primary_integrates_releases_and_retires_without_hand_run_git(
    standard_lane: DrillRepo,
) -> None:
    """Compositions A and E. The primary is parked from the lane it will
    integrate; the run records the parked position, release puts the worktree
    back there - detached at the new master - and the integrated lane retires
    from it. master is never left checked out, so the next preflight is free."""
    repo = standard_lane
    repo.switch(TARGET)
    parked = repo.run_dev_lanes("park", "-Apply")
    assert parked.returncode == EXIT_OK, _output(parked)
    assert _park_record(repo)["return_branch"] == TARGET

    started = _start(repo)
    assert started.returncode == EXIT_OK, _output(started)
    state = _state(repo)
    assert state["phase"] == "VERIFIED"
    assert state["integrate"]["return_position"] == "parked"
    assert state["integrate"]["return_sha"] == repo.sha(f"refs/remotes/{ORIGIN_MASTER}")

    parked_at = state["integrate"]["return_sha"]
    aborted = repo.run_dev_lanes("abort")
    assert aborted.returncode == EXIT_OK, _output(aborted)
    assert repo.is_detached() and repo.sha("HEAD") == parked_at
    assert _master_occupant(repo) is None and _state(repo) is None
    assert _start(repo, output_root="payload-after-abort").returncode == EXIT_OK
    merge = _operator_tail(repo)
    released = repo.run_dev_lanes("release")
    text = _output(released)

    assert released.returncode == EXIT_OK, text
    assert repo.is_detached() and repo.sha("HEAD") == merge
    assert _master_occupant(repo) is None, "release never leaves master checked out"
    record = _park_record(repo)
    assert record["parked_sha"] == merge
    assert record["return_branch"] == "", "the integrated lane is not a place to return to"
    assert f"retire -Branch {TARGET} -RepoRoot '{repo.root}' -Apply" in text

    retired = repo.run_dev_lanes("retire", "-Branch", TARGET, "-Apply")
    assert retired.returncode == EXIT_OK, _output(retired)
    assert not repo.exists_local(TARGET) and not repo.exists_origin(TARGET)

    preflight = repo.run_dev_lanes("preflight", "-Branch", RETURN_BRANCH)
    assert f"[OK] {DEFAULT_BRANCH} unoccupied" in _output(preflight)
    assert "return position: parked at" in _output(preflight)


# --- terminal-run cleanup and controller admission (BL-206 AP-A3) ----------

REGISTRY = Path("gepetto-devinfra") / "t3-cleanup"
OLD = 1_000_000_000  # an mtime long before any claim of these runs


def _safe(run_id: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "-" for c in run_id)


def _registry(repo: DrillRepo, run_id: str) -> Path:
    return repo.common_dir / REGISTRY / _safe(run_id)


def _archive(repo: DrillRepo, run_id: str) -> Path:
    return repo.common_dir / "gepetto-run-archive" / f"{_safe(run_id)}.json"


def _phase(repo: DrillRepo, run_id: str) -> str:
    return str(json.loads(_archive(repo, run_id).read_text(encoding="utf-8"))["phase"])


def _derived(repo: DrillRepo, batch_id: str, run_id: str | None = None) -> tuple[Path, Path]:
    """The batch's T3 basetemp and node trace, derived as the executor derives them:
    under the binding of `run_id` (default: the active run) and the active plan."""
    from os_devinfra.quality.contracts import EvidencePlan
    from os_devinfra.quality.integration import t3_basetemp
    from os_devinfra.quality.member_coverage import node_trace_path
    from os_devinfra.quality.temp_root import pinned_t3_run

    state = _state(repo)
    plan_path = Path(str(state["integrate"]["plan"]["path"]))
    plan = EvidencePlan.from_dict(json.loads(plan_path.read_text(encoding="utf-8")))
    batch = next(item for item in plan.batches if item.id == batch_id)
    with pinned_t3_run(run_id or str(state["run_id"])):
        return t3_basetemp(plan, batch), node_trace_path(plan, batch)


def _plant(basetemp: Path, trace: Path) -> tuple[Path, ...]:
    """What a FAIL leaves behind: a basetemp tree and a trace group."""
    (basetemp / "test_x0").mkdir(parents=True, exist_ok=True)
    (basetemp / "test_x0" / "data.txt").write_text("retained on fail\n", encoding="utf-8")
    trace.parent.mkdir(parents=True, exist_ok=True)
    group = (trace, trace.with_name(trace.name + ".progress"),
             trace.with_name(trace.name + ".shard.gw0"), trace.with_name(trace.name + ".31.tmp"))
    for path in group:
        path.write_text("tests/test_x.py::test_x\n", encoding="utf-8")
    return (basetemp, *group)


def _write(path: Path, *, old: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not the run's\n", encoding="utf-8")
    if old:
        os.utime(path, (OLD, OLD))
    return path


def _holder(anchor: Path) -> str | None:
    from os_devinfra.quality.t3_cleanup import claim_path

    claim = claim_path(anchor)
    return json.loads(claim.read_text(encoding="utf-8"))["run_id"] if claim.exists() else None


def _cleanup_lines(result) -> list[str]:
    return [line for line in result.stdout.splitlines() if line.startswith("T3_CLEANUP")]


def _of(lines: list[str], run_id: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """(summary, residue path -> reason, kept path -> reason) of one run's cleanup."""
    (index,) = [i for i, line in enumerate(lines) if f" run={run_id} " in line + " "]
    tail = []
    for line in lines[index + 1:]:
        if not line.startswith(("T3_CLEANUP_RESIDUE=", "T3_CLEANUP_KEPT=")):
            break
        tail.append(line)

    def split(prefix: str) -> dict[str, str]:
        return dict(line[len(prefix):-1].split(" (", 1) for line in tail if line.startswith(prefix))

    return lines[index], split("T3_CLEANUP_RESIDUE="), split("T3_CLEANUP_KEPT=")


def _cleanup(repo: DrillRepo, *scope: str) -> subprocess.CompletedProcess[str]:
    """The cleanup child exactly as the controller starts it."""
    return subprocess.run(
        [str(repo.root / ".venv/Scripts/python.exe"), "-m", "os_devinfra.quality.t3_cleanup",
         "run", "--repo-root", str(repo.root), *scope],
        capture_output=True, text=True, env=repo.env, cwd=str(repo.base), check=False,
    )


def _present(paths) -> list[Path]:
    return [path for path in paths if os.path.lexists(path)]


def _start_at(repo: DrillRepo, plan_path: Path):
    """`integrate start` with an explicit -EvidencePlanPath instead of -OutputRoot."""
    return repo.run_dev_lanes(
        "integrate", "start", "-Branch", TARGET, "-EvidencePlanPath", str(plan_path),
        "-ExecutionOwner", OWNER,
        "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"),
    )


@pytest.mark.parametrize("occupant", ["plan", "claim", "receipt"])
def test_an_occupied_explicit_plan_path_is_refused_before_anything_is_produced(
    standard_lane: DrillRepo, occupant: str,
) -> None:
    """MUST 4: no two runs share a plan, receipt or bundle path. What lies at an
    explicit -EvidencePlanPath, or as a T3 file in its directory, and no sweep
    proves an earlier terminal run's, refuses the run before it produces
    anything; the occupant is left exactly as found."""
    repo = standard_lane
    plan_path = repo.base / "explicit" / "evidence-plan.json"
    planted = {
        "plan": plan_path,
        "claim": plan_path.with_name(plan_path.name + ".t3claim"),
        "receipt": plan_path.with_name("receipt-batch-foreign.json"),
    }[occupant]
    _write(planted)
    before = sorted((path.name, path.read_bytes()) for path in planted.parent.iterdir())
    branch = repo.out(repo.root, "branch", "--show-current")

    result = _start_at(repo, plan_path)

    assert result.returncode == EXIT_BLOCKED, _output(result)
    assert "the T3 plan path is occupied by an earlier run; nothing was produced" in _output(result)
    assert f"occupied: {planted}" in _output(result), _output(result)
    assert _state(repo) is None
    (archived,) = os.listdir(repo.common_dir / "gepetto-run-archive")
    run_id = json.loads((repo.common_dir / "gepetto-run-archive" / archived).read_text("utf-8"))["run_id"]
    assert _phase(repo, run_id) == "ABORTED"
    assert _cleanup_lines(result) == [
        f"T3_CLEANUP=COMPLETE run={run_id} removed=0 residue=0 "
        "(no T3 artifact is registered for the run)"], _output(result)
    assert sorted((path.name, path.read_bytes()) for path in planted.parent.iterdir()) == before
    assert not _registry(repo, run_id).exists()
    assert repo.out(repo.root, "branch", "--show-current") == branch, "the run switched nothing"


def test_an_aborted_predecessor_at_the_same_plan_path_is_swept_before_the_check(
    standard_lane: DrillRepo,
) -> None:
    """MUST 4/8: the sweep of earlier terminal runs runs first, so an ABORTED run
    that used the same explicit plan path does not block the next one; the
    path is the next run's only after all of the earlier run's files are gone."""
    repo = standard_lane
    plan_path = repo.base / "explicit" / "evidence-plan.json"
    first = _start_at(repo, plan_path)
    assert first.returncode == EXIT_OK and _state(repo)["phase"] == "VERIFIED", _output(first)
    a_id = str(_state(repo)["run_id"])
    a_files = [plan_path, repo.bundle_path(),
               *(repo.receipt_path(str(item["id"])) for item in repo.plan_batches())]
    aborted = repo.run_dev_lanes("abort")
    assert aborted.returncode == EXIT_OK and _phase(repo, a_id) == "ABORTED", _output(aborted)
    assert _cleanup_lines(aborted) == [
        f"T3_CLEANUP=DIAGNOSTICS_KEPT run={a_id} removed=0 residue=0 "
        "(an aborted run's artifacts stay until the next T3)"], _output(aborted)
    assert all(path.is_file() for path in a_files) and _holder(plan_path) == a_id

    second = _start_at(repo, plan_path)
    assert second.returncode == EXIT_OK and _state(repo)["phase"] == "VERIFIED", _output(second)
    b_id = str(_state(repo)["run_id"])
    summary, residue, kept = _of(_cleanup_lines(second), a_id)
    assert summary.startswith(f"T3_CLEANUP=COMPLETE run={a_id} ") and not residue and not kept
    assert "the T3 plan path is occupied" not in _output(second)
    assert b_id != a_id and _holder(plan_path) == b_id and plan_path.is_file()
    assert not _registry(repo, a_id).exists() and _registry(repo, b_id).is_dir()


def test_release_removes_what_the_run_owns_and_a_killed_cleanup_retries(
    standard_lane: DrillRepo,
) -> None:
    """MUST 1-5: RELEASED removes exactly the run's registered groups; files that
    share a directory or name pattern with them stay; an undeletable file keeps
    the run INCOMPLETE and RELEASED; a held claim is in use; a cleanup killed
    mid-deletion leaves its obligation, and the retry completes it."""
    from os_devinfra.quality import t3_cleanup

    repo = standard_lane
    started = _start(repo)
    assert started.returncode == EXIT_OK and _state(repo)["phase"] == "VERIFIED", _output(started)
    run_id = str(_state(repo)["run_id"])
    payload = repo.payload_root()
    assert payload.name == _safe(run_id)
    batches = [str(item["id"]) for item in repo.plan_batches()]
    receipts = [repo.receipt_path(batch) for batch in batches]
    receipt = receipts[0]
    owned = [Path(str(_state(repo)["integrate"]["plan"]["path"])), repo.bundle_path(),
             *receipts, *(r.with_suffix(".timing.json") for r in receipts),
             *(r.with_suffix(".output.txt") for r in receipts)]
    assert all(path.is_file() for path in owned)
    owned += [_write(receipt.with_name(f"{receipt.name}.watchdog-killed-20260101T000000000Z-{_safe(run_id)}")),
              _write(receipt.with_name(receipt.name + ".4242.tmp"))]
    temps = {batch: _derived(repo, batch) for batch in batches}
    owned += [path for batch in batches for path in _plant(*temps[batch])]
    basetemp, trace = temps[batches[0]]
    foreign = [
        *_plant(basetemp.with_name("0" * 16 + "-" + "0" * 20),
                trace.with_name("f" * 16 + "-" + "f" * 20 + ".nodeids")),
        _write(trace.with_name(trace.name + ".foreign")),
        _write(trace.with_name(trace.name + ".77.tmp"), old=True),
        _write(receipt.with_name(receipt.name + ".foreign")),
        _write(receipt.with_name(receipt.name + ".watchdog-killed-20260101T000000000Z-run-other")),
        _write(receipt.with_name(receipt.name + ".99.tmp"), old=True),
        _write(payload / "operator-notes.txt"),
    ]
    held = basetemp / "test_x0" / "data.txt"
    _operator_tail(repo)

    with open(held, "rb"):  # an open handle: Windows refuses to delete the file
        released = repo.run_dev_lanes("release")
    assert released.returncode == EXIT_OK, _output(released)
    assert _state(repo) is None and _phase(repo, run_id) == "RELEASED"
    summary, residue, kept = _of(_cleanup_lines(released), run_id)
    assert summary.startswith(f"T3_CLEANUP=INCOMPLETE run={run_id} "), _output(released)
    assert list(residue) == [str(basetemp)] and not kept, _output(released)
    assert _present(owned) == [basetemp], _present(owned)
    assert all(path.exists() for path in foreign)
    assert _holder(basetemp) == run_id and _registry(repo, run_id).is_dir()

    # Exclusion: a producer holding the claim makes the path in use; nothing goes.
    claim, _ = t3_cleanup._acquire(t3_cleanup.claim_path(basetemp), holder=None, wait=0)
    assert claim is not None
    try:
        busy = _cleanup(repo, "--run-id", run_id)
    finally:
        claim.release()
    summary, residue, _ = _of(_cleanup_lines(busy), run_id)
    assert busy.returncode == 1 and residue == {str(basetemp): "in use by a running producer"}, busy.stdout
    assert held.exists()

    # Killed mid-deletion: the claim and the note that oblige the retry survive.
    bulk = basetemp / "bulk"
    bulk.mkdir()
    for index in range(30000):
        (bulk / f"f{index:05d}").write_bytes(b"")
    child = subprocess.Popen(
        [str(repo.root / ".venv/Scripts/python.exe"), "-m", "os_devinfra.quality.t3_cleanup",
         "run", "--repo-root", str(repo.root), "--run-id", run_id],
        env=repo.env, cwd=str(repo.base), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 120
    try:
        while (remaining := len(os.listdir(bulk))) > 29000:
            assert child.poll() is None and time.monotonic() < deadline, "cleanup ended before the kill"
            time.sleep(0.005)
    finally:
        child.kill()
        child.wait()
    assert 0 < len(os.listdir(bulk)) <= remaining
    assert _holder(basetemp) == run_id and _registry(repo, run_id).is_dir()

    retried = _cleanup(repo, "--run-id", run_id)
    summary, residue, kept = _of(_cleanup_lines(retried), run_id)
    assert retried.returncode == 0 and summary.startswith(f"T3_CLEANUP=COMPLETE run={run_id} "), retried.stdout
    assert not residue and list(kept) == [str(payload)], retried.stdout
    assert not _present(owned) and not _present(t3_cleanup.claim_path(path) for path in owned)
    assert all(path.exists() for path in foreign)
    assert not _registry(repo, run_id).exists() and _phase(repo, run_id) == "RELEASED"


_PRODUCER_CHILD = """
import json, sys
from pathlib import Path
from os_devinfra.quality.t3_cleanup import produce
root, kind, anchor, run_id, batch_id = sys.argv[1:6]
with produce(Path(root), kind, Path(anchor), lambda: run_id, batch_id=batch_id):
    for path, text in json.load(sys.stdin):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")
"""


def _produce_elevated(repo: DrillRepo, batch_id: str) -> tuple[Path, ...]:
    """The elevated stand-in's artifacts, produced the way its executor produces
    them: under the run's claims, after authorizing against the control state,
    by a process of its own that has ended (WO-206-A3b4: a claim whose producer
    still exists refuses cleanup). Its timing reaches a sidecar the store never
    received."""
    from os_devinfra.quality.t3_cleanup import KIND_RECEIPT, KIND_TEMP

    run_id = str(_state(repo)["run_id"])
    basetemp, trace = _derived(repo, batch_id)
    group = (trace, trace.with_name(trace.name + ".progress"),
             trace.with_name(trace.name + ".shard.gw0"), trace.with_name(trace.name + ".31.tmp"))
    sidecar = repo.receipt_path(batch_id).with_suffix(".timing.json")
    for kind, anchor, writes in (
        (KIND_TEMP, basetemp, [(basetemp / "test_x0" / "data.txt", "retained on fail\n"),
                               *((path, "tests/test_x.py::test_x\n") for path in group)]),
        (KIND_RECEIPT, repo.receipt_path(batch_id), [(sidecar, json.dumps({
            "schema": "gepetto-gate-timing-sidecar-v2", "run_id": run_id, "batch_id": batch_id,
            "receipt_digest": "0" * 64}) + "\n")]),
    ):
        assert _state(repo)["run_id"] == run_id
        subprocess.run(
            [sys.executable, "-B", "-c", _PRODUCER_CHILD, str(repo.root), kind, str(anchor),
             run_id, batch_id],
            input=json.dumps([[str(path), text] for path, text in writes]), text=True,
            check=True, capture_output=True, timeout=120, cwd=str(repo.base),
            env={**repo.env, "PYTHONPATH": str(Path(__file__).resolve().parents[2]), "PYTHONDONTWRITEBYTECODE": "1"},
        )
    return (basetemp, *group, sidecar)


@pytest.mark.parametrize("route", ["abort", "recover abort"])
def test_an_aborted_run_keeps_its_diagnostics_until_the_next_t3_removes_them(
    lane: DrillRepo, route: str,
) -> None:
    """MUST 8: recover lock and resume delete nothing; the terminal pass of abort
    and recover abort removes nothing either -- every artifact stays for
    diagnosis, its timing irrelevant; a repeated cleanup is idempotent and never
    reopens the run; the next T3, holding the slot, removes all of it."""
    repo = lane
    paused = _start(repo)
    assert paused.returncode == EXIT_OK and _state(repo)["phase"] == "INTEGRATING", _output(paused)
    run_id = str(_state(repo)["run_id"])
    payload = repo.payload_root()
    standards = [str(item["id"]) for item in _batches(repo, "standard")]
    (elevated,) = (str(item["id"]) for item in _batches(repo, "elevated"))
    s_temp = tuple(path for batch in standards for path in _plant(*_derived(repo, batch)))
    *e_temp, e_sidecar = _produce_elevated(repo, elevated)
    s_receipts = [repo.receipt_path(batch) for batch in standards]
    diagnostics = [Path(str(_state(repo)["integrate"]["plan"]["path"])), *s_receipts,
                   *(r.with_suffix(".timing.json") for r in s_receipts),
                   *(r.with_suffix(".output.txt") for r in s_receipts), e_sidecar]
    everything = (*s_temp, *e_temp, *diagnostics)
    assert all(path.exists() for path in everything)

    for action in ("lock", "resume"):
        recovered = repo.run_dev_lanes("recover", action, "-Apply")
        assert recovered.returncode == EXIT_OK, _output(recovered)
        assert not _cleanup_lines(recovered)
    assert all(path.exists() for path in everything)

    aborted = repo.run_dev_lanes(*route.split(), *(["-Apply"] if route != "abort" else []))
    assert aborted.returncode == EXIT_OK, _output(aborted)
    assert _phase(repo, run_id) == "ABORTED" and _state(repo) is None
    lines = _cleanup_lines(aborted)
    assert lines == [f"T3_CLEANUP=DIAGNOSTICS_KEPT run={run_id} removed=0 residue=0 "
                     "(an aborted run's artifacts stay until the next T3)"], _output(aborted)
    assert all(path.exists() for path in everything)

    archive = _archive(repo, run_id).read_bytes()
    again = _cleanup(repo, "--run-id", run_id)
    assert again.returncode == 0 and _cleanup_lines(again) == lines, again.stdout + again.stderr
    assert _archive(repo, run_id).read_bytes() == archive and _state(repo) is None
    assert all(path.exists() for path in everything)

    resumed = _start(repo, output_root="payload")
    assert resumed.returncode == EXIT_OK and _state(repo)["run_id"] != run_id, _output(resumed)
    summary, residue, kept = _of(_cleanup_lines(resumed), run_id)
    assert summary.startswith(f"T3_CLEANUP=COMPLETE run={run_id} ") and not residue and not kept
    assert not _present((*everything, payload))
    assert not _registry(repo, run_id).exists()
    assert _archive(repo, run_id).read_bytes() == archive


def claim_path(anchor: Path) -> Path:
    from os_devinfra.quality.t3_cleanup import claim_path as derive

    return derive(anchor)


def _execute_child(repo: DrillRepo, run_id: str, plan: Path, batch_id: str, output: Path):
    """The controller's `execute` child, with the run id the caller names, in the
    environment `Invoke-CanonicalPython` gives it."""
    from tests.process_support import verified_product_pythonpath

    payload = _state(repo)["integrate"]
    env = {**repo.env, "PYTHONDONTWRITEBYTECODE": "1", "OS_DEVINFRA_PRODUCT_ROOT": str(repo.root),
           "PYTHONPATH": verified_product_pythonpath(repo.root)}
    return subprocess.run(
        [str(repo.root / ".venv/Scripts/python.exe"), "-B", "-c",
         "from os_devinfra.quality.integration import _cli; raise SystemExit(_cli())",
         "--run-id", run_id, "execute", "--repo-root", str(repo.root),
         "--candidate", str(payload["candidate"]), "--execution-owner", OWNER,
         "--policy", str(payload["policy"]), "--plan", str(plan), "--batch", batch_id,
         "--powershell", str(PWSH), "--output", str(output)],
        capture_output=True, text=True, env=env, cwd=str(repo.root), check=False,
    )


def test_two_runs_of_one_candidate_never_share_a_path(lane: DrillRepo) -> None:
    """MUST 1/5/6/7/9: a second run of the same candidate and plan derives paths
    disjoint from the first's. It neither waits for nor touches the first's
    files -- not while one of them cannot be deleted, not while the timing store
    is unavailable (each batch says so, by run and batch, and still passes); the
    first run's files go only through its own sweep. An `execute` carrying the
    first run's id under the second run, same plan, is refused and produces
    nothing."""
    repo = lane
    first = _start(repo)
    assert first.returncode == EXIT_OK and _state(repo)["phase"] == "INTEGRATING", _output(first)
    a_id = str(_state(repo)["run_id"])
    a_plan = Path(str(_state(repo)["integrate"]["plan"]["path"]))
    standards = [str(item["id"]) for item in _batches(repo, "standard")]
    (elevated,) = (str(item["id"]) for item in _batches(repo, "elevated"))
    a_paths = {batch: _derived(repo, batch) for batch in (*standards, elevated)}
    a_plan_bytes = a_plan.read_bytes()
    *a_temp, a_sidecar = _produce_elevated(repo, elevated)
    held = a_temp[0] / "test_x0" / "data.txt"
    aborted = repo.run_dev_lanes("abort")
    assert aborted.returncode == EXIT_OK and _phase(repo, a_id) == "ABORTED", _output(aborted)
    assert all(path.exists() for path in (*a_temp, a_sidecar))

    # The timing store becomes unavailable: its directory is a file now.
    timing = repo.common_dir / "gepetto-devinfra" / "timing"
    if timing.exists():
        timing.rename(timing.with_name("timing.aside"))
    timing.write_text("not a directory\n", encoding="utf-8")

    with open(held, "rb"):  # an open handle: Windows refuses to delete the file
        second = _start(repo)
    assert second.returncode == EXIT_OK and _state(repo)["phase"] == "INTEGRATING", _output(second)
    b_id = str(_state(repo)["run_id"])
    b_plan = Path(str(_state(repo)["integrate"]["plan"]["path"]))
    assert b_id != a_id and b_plan != a_plan
    assert b_plan.read_bytes() == a_plan_bytes, "the same candidate locks the same plan"
    b_paths = {batch: _derived(repo, batch) for batch in (*standards, elevated)}
    assert not {p for pair in a_paths.values() for p in pair} & {p for pair in b_paths.values() for p in pair}
    out = _output(second)
    for batch in standards:
        assert f"T3_TIMING_STORE_UNAVAILABLE run={b_id} batch={batch}: store unavailable" in out, out
        assert _holder(b_paths[batch][0]) == b_id
    assert "in use by another process" not in out and "claimed by run" not in out
    # The first run's files went through its sweep only; the undeletable one stays.
    summary, residue, _ = _of(_cleanup_lines(second), a_id)
    assert summary.startswith(f"T3_CLEANUP=INCOMPLETE run={a_id} "), out
    assert list(residue) == [str(a_temp[0])], out
    assert held.exists() and _holder(a_temp[0]) == a_id

    # A late `execute` of the first run, same plan, under the second run.
    stale = repo.payload_root() / "stale-receipt.json"
    late = _execute_child(repo, a_id, b_plan, standards[0], stale)
    assert late.returncode == EXIT_BLOCKED, late.stdout + late.stderr
    assert f"RUN_BINDING_MISMATCH: this T3 command belongs to run {a_id}" in late.stderr, late.stderr
    a_basetemp, a_trace = a_paths[standards[0]]
    assert not _present((stale, claim_path(stale), a_basetemp, claim_path(a_basetemp), a_trace))
    assert _state(repo)["run_id"] == b_id and _state(repo)["phase"] == "INTEGRATING"

    swept = _cleanup(repo, "--pending")
    summary, residue, kept = _of(_cleanup_lines(swept), a_id)
    assert swept.returncode == 0 and summary.startswith(f"T3_CLEANUP=COMPLETE run={a_id} "), swept.stdout
    assert not residue and not kept and not _present(a_temp)
    assert f"run={b_id}" not in swept.stdout, "the active run is never swept"
    assert all(_holder(b_paths[batch][0]) == b_id for batch in standards)
    assert _registry(repo, b_id).is_dir() and not _registry(repo, a_id).exists()


@pytest.mark.parametrize("command", ["prepare", "integrate start"])
@pytest.mark.parametrize(("variable", "named"), [
    ({"GEPETTO_ROOT": r"C:\not-a-gate"}, "GEPETTO_ROOT"),
    ({"GIT_CONFIG_COUNT": "1"}, "GIT_CONFIG_KEY_0"),
], ids=["instance-variable", "git-config-set"])
def test_a_bad_gate_environment_refuses_before_anything_changes(
    standard_lane: DrillRepo, command: str, variable: dict[str, str], named: str,
) -> None:
    repo = standard_lane
    repo.advance_origin(DEFAULT_BRANCH, fetch=False)  # a fetch would now move a ref
    record_dir = repo.common_dir / REGISTRY / "run-earlier"
    record_dir.mkdir(parents=True)
    earlier = record_dir / "run.json"
    earlier.write_text('{"schema": "gepetto-t3-registration-v1", "run_id": "run:earlier"}\n',
                       encoding="utf-8")

    def listing(directory: Path) -> list[tuple[str, bytes]]:
        return sorted((name, (directory / name).read_bytes()) for name in os.listdir(directory)
                      ) if directory.is_dir() else []

    def observed() -> tuple[object, ...]:
        lifecycle = (repo.read_control_state(), _park_record(repo),
                     listing(repo.common_dir / "gepetto-run-archive"), listing(record_dir))
        return (repo.snapshot_refs(), repo.fetch_record(), lifecycle,
                repo.out(repo.root, "status", "--porcelain", "--untracked-files=all"),
                earlier.read_bytes())

    before = observed()
    result = repo.run_dev_lanes(
        *command.split(), "-Branch", TARGET, "-OutputRoot", str(repo.base / "payload"),
        "-ExecutionOwner", OWNER, env_extra=variable,
    )
    assert _result_block(result)["RESULT"] == "BLOCKED", _output(result)
    assert result.returncode == EXIT_BLOCKED
    assert f"GATE_ENVIRONMENT_REFUSED (T3 {command}): {named}" in _output(result)
    assert r"C:\not-a-gate" not in _output(result), "diagnostics name keys, never values"
    assert observed() == before
    assert not (repo.base / "payload").exists()
