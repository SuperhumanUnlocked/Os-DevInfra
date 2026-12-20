"""Ownership and cleanup of a T3 run's artifacts (BL-206 AP-A3).

A T3 run produces four kinds of artifact, each through one producer:

- `plan`: the evidence plan (`integration` CLI `plan`);
- `temp`: one batch's basetemp `gepetto-t3/<lane>/<run16>-<batch>` and its node
  trace group `gepetto-t3/<lane>/<run16>-<batch>.nodeids[.*]` beside it, in the
  temp root that batch ran under (`integration` CLI `execute`);
- `receipt`: one batch's receipt with its `.output.txt` and `.timing.json`
  (`execute`), and the receipts the controller set aside after a watchdog kill,
  which carry the run id in their name;
- `bundle`: the evidence bundle (`assemble`).

**Run-specific paths.** Every T3 path names its run: temp paths by the run token
(`temp_root.pinned_t3_run`), the plan, receipts and bundle by the run's payload
directory, which the controller refuses to share with an earlier run. A path is
therefore never another run's to take over, and no run waits for or touches what
an earlier one left. Entries in the earlier, plan-named format
(`gepetto-t3/<lane>/<plan16>-<batch>`) are registered to no run and are left
untouched (PL ruling E23).

**Claims (exclusion).** Every producer holds a claim on the artifact's path for
as long as it writes there: `<anchor>.t3claim` beside the artifact, locked with an
OS byte-range lock and naming the run that produced there. A producer takes its
claim, then authorizes against the active control state while holding it, so a
run that has become terminal never produces again. A claim naming another run,
or files at the path without a claim, are refused: nothing is produced. The
cleaner takes the same claim without waiting and deletes only while it holds it.
A claim is verified, once locked, to still be the file at its path.

**Crash consistency.** A claim comes into being whole: its holder data (run,
kind, batch, time, and the producing process's pid and creation time) is
written to a private file and renamed onto the free claim name, so a claim is
absent or complete, never half-written, whenever its producer dies. It is never
rewritten: a retry of the same run keeps the original holder and time, and
records its own process in an attempt marker `<claim>.attempt-<pid>-<created>`
beside it. Absent, empty and damaged claims are three distinct states; only a
foreign writer or an older format leaves the last two. A claim alone never gives
the run what lies at the path: the note is written first, and `<claim>.owned`
confirms ownership once an attempt's occupancy check passed under the claim;
until then every attempt checks occupancy again and the sweep deletes nothing
there. The confirmation names the claim it confirms (the digest of its bytes);
one left by an earlier claim confirms nothing. A claim is reused only for the
same run, artifact kind and batch (WO-206-A3b6). Names match as the file system matches them (case-insensitively on
Windows).

**Earlier writers.** The T3 executor puts itself into a new job with
kill-on-close as its only limit before any claim or spawn (`contain_attempt`), so
every process of an attempt ends with the executor however it ends. A retry, the
cleaner and the watchdog's set-aside refuse while any recorded process of an
earlier attempt -- the holder or a marker -- still exists, proven by pid and
creation time, never by a held handle; a process this caller cannot open is
judged by the system's process list. Permanent named residual (PL ruling E20):
after a recorded executor is observed ended they wait SETTLE_SECONDS once, for
the job members Windows is still ending (measured 6 to 11 ms, up to 26 ms with
heavy members). No completion proof is built: the job-level zero signals clear
5 to 10 ms before the members have ended, and the one signal that coincides
with completion needs a job handle, which dies with its holder -- a holder that
is itself killed leaves nothing that could prove completion.

**Registration (obligation).** Before it produces, a producer records a note in
the run's registration directory, `<git common dir>/gepetto-devinfra/t3-cleanup/
<run>/`. Nothing is produced unless the note is durable, so every artifact of a
run is discoverable after any interruption, whether or not the terminal command
ran its cleanup. The registration goes only when the run's cleanup is COMPLETE.

**Ownership.** A run owns an artifact when (1) its own producer, authorized by
the run's control state, registered the path, (2) the run's archive agrees with
the note (run token, batch, plan path, bundle path) and (3) the claim still
names the run. Anything else is kept and reported.

**Cleanup -- the one T3 mechanism.** `run --run-id` at the terminal command;
`run --pending` at the next T3, after it holds the control state. Nothing is
deleted unless the archive shows the run integrate RELEASED or ABORTED and the
run no longer holds the control state. RELEASED removes everything the run owns;
the terminal ABORTED pass removes nothing (DIAGNOSTICS_KEPT), and the next T3
removes all of it. Timing is no condition: a batch's timing is the store's or
was reported missing when the batch ran. Every deletion is verified; COMPLETE
means every registered artifact is proven gone. Anything else is INCOMPLETE with
a reason per path, and the registration stays for a retry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contracts import ContractError
from .temp_root import T3_RUN_ID, T3_RUN_TOKEN_LENGTH

REGISTRY_RELATIVE = Path("gepetto-devinfra") / "t3-cleanup"
REGISTRATION_FILE = "run.json"
SCHEMA_REGISTRATION = "gepetto-t3-registration-v1"
SCHEMA_NOTE = "gepetto-t3-artifact-v1"
SCHEMA_CLAIM = "gepetto-t3-claim-v2"
#: `<claim>.owned`: names the claim it confirms by the digest of its bytes
#: (a claim is never rewritten, so its bytes identify it) (WO-206-A3b6).
SCHEMA_CONFIRMATION = "gepetto-t3-confirmation-v1"
CLAIM_SUFFIX = ".t3claim"
ATTEMPT_INFIX = ".attempt-"
CLAIM_ABSENT = "absent"
CLAIM_EMPTY = "empty"
CLAIM_DAMAGED = "damaged"
CLAIM_VALID = "valid"
#: The attempt job's one limit (PL ruling on WO-206-A3b4, Option A).
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
#: How long a producer waits for a claim another process holds. A cleaner never
#: waits: a held claim is an artifact in use.
CLAIM_WAIT_SECONDS = 120.0

KIND_PLAN = "plan"
KIND_TEMP = "temp"
KIND_RECEIPT = "receipt"
KIND_BUNDLE = "bundle"
KINDS = (KIND_PLAN, KIND_TEMP, KIND_RECEIPT, KIND_BUNDLE)

#: The controller's names, restated as `integration.CONTROL_STATE_FILENAME` is.
CONTROL_STATE_FILENAME = "gepetto-run-state.json"
CONTROL_ARCHIVE_DIR = "gepetto-run-archive"
KIND_INTEGRATE = "integrate"
RELEASED = "RELEASED"
ABORTED = "ABORTED"
TERMINAL_PHASES = (RELEASED, ABORTED)
RECEIPT_PREFIX = "receipt-"
BUNDLE_NAME = "evidence-bundle.json"
T3_TEMP_ROOT = "gepetto-t3"

COMPLETE = "COMPLETE"
DIAGNOSTICS_KEPT = "DIAGNOSTICS_KEPT"
INCOMPLETE = "INCOMPLETE"
PENDING = "PENDING"

#: The file a producer creates beside its claim once its occupancy check has
#: passed: from then on the path is durably the claim's run's (MUST 1, WO-206-A3b5).
CONFIRMED_SUFFIX = ".owned"
#: Permanent named residual (PL rulings on WO-206-A3b5 and E20): Windows ends the
#: members of the attempt job asynchronously after the executor itself has ended
#: (measured 6 to 11 ms, up to 26 ms with heavy members). Retry, cleanup and
#: set-aside wait this long once per invocation after a recorded executor was
#: observed ended. No completion proof replaces it (module docstring).
SETTLE_SECONDS = 2.0

#: Names are matched as the file system matches them: case-insensitively on
#: Windows (MUST 3, WO-206-A3b5).
_NAME_FLAGS = re.IGNORECASE if os.name == "nt" else 0
_UNSAFE = re.compile(r"[^0-9A-Za-z._-]")
_TRACE_COMPANION = re.compile(
    r"(?:\.progress|\.shard\.[0-9A-Za-z_-]+|\.collected\.[0-9A-Za-z_-]+)?(?:\.\d+\.tmp)?",
    _NAME_FLAGS)


def _same_name(first: str, second: str) -> bool:
    return os.path.normcase(first) == os.path.normcase(second)


def _has_prefix(name: str, prefix: str) -> bool:
    return os.path.normcase(name).startswith(os.path.normcase(prefix))


class CleanupError(Exception):
    """A cleanup step that cannot run; nothing was deleted by it."""


class ClaimBusy(CleanupError):
    """Another process holds the claim."""


def safe_run(run_id: str) -> str:
    """The controller's file-name form of a run id (`Close-ControlState`)."""
    return _UNSAFE.sub("-", run_id)


def run_token(run_id: str) -> str | None:
    """The token a controller run's T3 temp paths carry (`temp_root.t3_run_token`)."""
    match = T3_RUN_ID.fullmatch(run_id)
    return match.group(1)[:T3_RUN_TOKEN_LENGTH] if match else None


def _absolute(path: Path | str) -> Path:
    return Path(os.path.abspath(os.fspath(path)))


def _same_path(left: Path | str, right: Path | str) -> bool:
    return os.path.normcase(str(_absolute(left))) == os.path.normcase(str(_absolute(right)))


def common_directory(repo_root: Path) -> Path:
    from ..revisions import RevisionError
    from ..revisions import common_directory as resolve

    try:
        return resolve(repo_root)
    except RevisionError as error:
        raise CleanupError(f"no Git common directory for {repo_root}: {error}") from error


def _json_dict(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _write_durable(path: Path, value: Mapping[str, Any]) -> None:
    """Flushed to disk, then renamed into place beside itself."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    data = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _is_link(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


# --- processes of an attempt -------------------------------------------------

_PROCESS_API: Any = None
_CONTAINED = False


def _process_api() -> Any:
    global _PROCESS_API
    if _PROCESS_API is None:
        import ctypes
        from ctypes import wintypes

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.GetCurrentProcess.restype = wintypes.HANDLE
        api.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        api.OpenProcess.restype = wintypes.HANDLE
        api.GetProcessTimes.argtypes = (wintypes.HANDLE, *(ctypes.POINTER(wintypes.FILETIME),) * 4)
        api.GetProcessTimes.restype = wintypes.BOOL
        api.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        api.WaitForSingleObject.restype = wintypes.DWORD
        api.CloseHandle.argtypes = (wintypes.HANDLE,)
        api.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        api.CreateJobObjectW.restype = wintypes.HANDLE
        api.SetInformationJobObject.argtypes = (
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        api.SetInformationJobObject.restype = wintypes.BOOL
        api.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        api.AssignProcessToJobObject.restype = wintypes.BOOL
        _PROCESS_API = api
    return _PROCESS_API


def _creation_time(handle: Any) -> int:
    import ctypes
    from ctypes import wintypes

    times = [wintypes.FILETIME() for _ in range(4)]
    if not _process_api().GetProcessTimes(handle, *(ctypes.byref(item) for item in times)):
        raise OSError(ctypes.get_last_error(), "GetProcessTimes failed")
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def process_identity() -> dict[str, int]:
    """This process: its pid and its creation time, which no later process with
    the same pid shares."""
    if os.name != "nt":
        return {"pid": os.getpid(), "created": 0}
    return {"pid": os.getpid(), "created": _creation_time(_process_api().GetCurrentProcess())}


def process_exists(pid: int, created: int) -> bool:
    """True while the process `pid` created at `created` has not ended -- and
    whenever that cannot be proven, so an unknown process counts as alive. A
    process that has ended has closed its handles first, the attempt job's
    among them, which is what ended the rest of its attempt."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True
    import ctypes

    api = _process_api()
    # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    handle = api.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # ERROR_INVALID_PARAMETER: no such process
            return False
        return _listed_alive(pid, created)
    try:
        try:
            if _creation_time(handle) != created:
                return False  # the pid names a later process now
        except OSError:
            return _listed_alive(pid, created)
        return api.WaitForSingleObject(handle, 0) != 0  # WAIT_OBJECT_0: it has ended
    finally:
        api.CloseHandle(handle)


def _listed_alive(pid: int, created: int) -> bool:
    """For a process this caller cannot open (a SYSTEM service, a protected
    process): alive only while the system's process list names `pid` with
    `created`. The list needs no process handle; a pid listed with another
    creation time was reused, so the recorded process has ended. A list that
    cannot be read counts as alive (WO-206-A3b5 MUST 4, measured)."""
    table = _system_processes()
    if table is None:
        return True
    return table.get(pid) == created


def _system_processes() -> dict[int, int] | None:
    """{pid: creation time} of every process, from
    NtQuerySystemInformation(SystemProcessInformation); None when unreadable."""
    import ctypes

    if ctypes.sizeof(ctypes.c_void_p) != 8:
        return None  # the offsets below are the 64-bit layout
    try:
        ntdll = ctypes.WinDLL("ntdll")
        query = ntdll.NtQuerySystemInformation
        query.argtypes = (ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                          ctypes.POINTER(ctypes.c_ulong))
        query.restype = ctypes.c_long
        size = ctypes.c_ulong(1 << 20)
        for _ in range(8):
            buffer = ctypes.create_string_buffer(size.value)
            status = query(5, buffer, size, ctypes.byref(size)) & 0xFFFFFFFF
            if status == 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
                size = ctypes.c_ulong(max(size.value, len(buffer)) * 2)
                continue
            if status != 0:
                return None
            raw = buffer.raw
            table: dict[int, int] = {}
            offset = 0
            while True:
                following = int.from_bytes(raw[offset:offset + 4], "little")
                table[int.from_bytes(raw[offset + 0x50:offset + 0x58], "little")] = \
                    int.from_bytes(raw[offset + 0x20:offset + 0x28], "little")
                if not following:
                    return table
                offset += following
        return None
    except (OSError, AttributeError, ValueError):
        return None


class _Settle:
    """One wait of SETTLE_SECONDS per invocation, after a recorded executor of an
    earlier attempt was observed ended (permanent named residual, PL ruling E20)."""

    def __init__(self) -> None:
        self.done = False

    def __call__(self) -> None:
        if not self.done:
            self.done = True
            time.sleep(SETTLE_SECONDS)


def packaged_powershell(powershell: Path | None, search_path: str | None) -> list[str]:
    """Which pwsh of this attempt is a packaged (MSIX) app: `--powershell`,
    and the `pwsh` the providers resolve from `search_path` (their PATH).

    Windows starts a packaged app outside every job its starter is in, so the
    attempt job does not end what is started through it (measured, WO-206-A3b4).
    By PL ruling this is a named residual, warned per batch, never refused. A
    path counts when it, or what it resolves to, lies under a `WindowsApps`
    directory (the package root or the per-user alias directory). Returns the
    sources by name, never their paths.
    """
    import shutil

    def packaged(path: str | os.PathLike[str]) -> bool:
        seen = {os.fspath(path)}
        try:
            seen.add(os.path.realpath(path))
        except (OSError, ValueError):
            pass
        return any("windowsapps" in (part.lower() for part in Path(item).parts) for item in seen)

    found = []
    if powershell is not None and packaged(powershell):
        found.append("--powershell")
    resolved = shutil.which("pwsh", path=search_path)
    if resolved is not None and packaged(resolved):
        found.append("pwsh on the providers' PATH")
    return found


def packaged_powershell_warning(run_id: str, batch_id: str, sources: list[str]) -> str:
    return (f"[WARN] T3_PACKAGED_POWERSHELL run={run_id} batch={batch_id}: "
            f"{' and '.join(sources)} is a packaged (WindowsApps) pwsh; processes started "
            "through a packaged pwsh are not ended with the attempt")


def contain_attempt() -> None:
    """Put this T3 executor process into a new, unnamed job whose one limit is
    kill-on-close, before it takes any claim or starts any process (PL ruling on
    WO-206-A3b4, Option A). Every process the attempt starts belongs to the job
    from birth; the executor holds the only handle, so when the executor ends --
    normally, by the watchdog or by a crash -- the system ends all of them. A
    job that cannot be set up refuses the attempt; nothing is produced."""
    global _CONTAINED
    if _CONTAINED:
        return
    refused = "T3_ATTEMPT_JOB_REFUSED: the T3 attempt job could not be set up ({}); nothing was produced"
    if os.name != "nt":
        raise ContractError(refused.format("Windows job objects are required"))
    import ctypes

    api = _process_api()

    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32),
                    ("SchedulingClass", ctypes.c_uint32)]

    class _Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    job = api.CreateJobObjectW(None, None)
    if not job:
        raise ContractError(refused.format(f"CreateJobObject failed, Windows error {ctypes.get_last_error()}"))
    info = _Extended()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    for name, done in (
        ("SetInformationJobObject", lambda: api.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info))),  # JobObjectExtendedLimitInformation
        ("AssignProcessToJobObject", lambda: api.AssignProcessToJobObject(
            job, api.GetCurrentProcess())),
    ):
        if not done():
            error = ctypes.get_last_error()
            api.CloseHandle(job)
            raise ContractError(refused.format(f"{name} failed, Windows error {error}"))
    # The handle stays open for the life of this process: closing it, which the
    # system does when the process ends, is what ends the attempt's processes.
    _CONTAINED = True


# --- claims ------------------------------------------------------------------


def claim_path(anchor: Path) -> Path:
    anchor = _absolute(anchor)
    return anchor.with_name(anchor.name + CLAIM_SUFFIX)


_KERNEL32: Any = None


def _open_claim(path: Path, create: bool) -> int:
    """A read/write descriptor; on Windows shared for delete, so that the holder
    can remove the name while it still holds the lock."""
    if os.name != "nt":
        return os.open(path, os.O_RDWR | (os.O_CREAT if create else 0), 0o644)
    import ctypes
    import msvcrt
    from ctypes import wintypes

    global _KERNEL32
    if _KERNEL32 is None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.argtypes = (
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        _KERNEL32 = kernel32
    handle = _KERNEL32.CreateFileW(
        str(path), 0x80000000 | 0x40000000,  # GENERIC_READ | GENERIC_WRITE
        0x1 | 0x2 | 0x4,  # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
        None, 4 if create else 3,  # OPEN_ALWAYS | OPEN_EXISTING
        0x80, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        error = ctypes.get_last_error()
        if error in (2, 3):
            raise FileNotFoundError(error, "claim not found", str(path))
        if error in (5, 32, 303):  # access denied, sharing violation, delete pending
            raise PermissionError(error, "claim not openable now", str(path))
        raise ctypes.WinError(error)
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDWR)
    except BaseException:
        _KERNEL32.CloseHandle(handle)
        raise


def _try_lock(fd: int) -> bool:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def _same_file(fd: int, path: Path) -> bool:
    try:
        named = os.stat(path)
    except OSError:
        return False
    held = os.fstat(fd)
    return (held.st_dev, held.st_ino) == (named.st_dev, named.st_ino)


def _holder_valid(value: Any) -> bool:
    return (isinstance(value, dict) and value.get("schema") == SCHEMA_CLAIM
            and isinstance(value.get("run_id"), str) and bool(value["run_id"])
            and isinstance(value.get("pid"), int) and isinstance(value.get("created"), int)
            and isinstance(value.get("acquired_ns"), int))


class _Claim:
    def __init__(self, path: Path, fd: int) -> None:
        self.path = path
        self.fd: int | None = fd

    def state(self) -> tuple[str, dict[str, Any] | None]:
        """(`valid`, holder), (`empty`, None) or (`damaged`, None). A claim is
        created whole, so empty or damaged means a writer other than a T3
        producer of this format."""
        data = self.data()
        if not data:
            return CLAIM_EMPTY, None
        try:
            value = json.loads(data.decode("utf-8"))
        except ValueError:
            return CLAIM_DAMAGED, None
        return (CLAIM_VALID, value) if _holder_valid(value) else (CLAIM_DAMAGED, None)

    def data(self) -> bytes:
        """The claim's bytes, read through the held descriptor."""
        assert self.fd is not None
        os.lseek(self.fd, 0, os.SEEK_SET)
        chunks = []
        while chunk := os.read(self.fd, 65536):
            chunks.append(chunk)
        return b"".join(chunks)

    def remove(self) -> None:
        """Unlink the claim while still holding it, then let it go."""
        try:
            os.unlink(self.path)
        finally:
            self.release()

    def release(self) -> None:
        if self.fd is None:
            return
        _unlock(self.fd)
        os.close(self.fd)
        self.fd = None


def _claim_bytes(holder: Mapping[str, Any]) -> bytes:
    return (json.dumps(dict(holder), sort_keys=True) + "\n").encode("utf-8")


def _create_claim(path: Path, holder: Mapping[str, Any]) -> bool:
    """Bring the claim into being whole: written to a private file, then renamed
    onto the claim name, which refuses an existing one. True when this call made
    it; False when a claim was already there. A death before the rename leaves
    only the private `<claim>.<pid>.tmp`, never a claim."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    data = _claim_bytes(holder)
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            if os.name == "nt":
                os.rename(temporary, path)  # MoveFileEx without REPLACE_EXISTING
            else:
                os.link(temporary, path)
        except FileExistsError:
            return False
        return True
    finally:
        if os.path.lexists(temporary):
            temporary.unlink()


def _acquire(path: Path, *, holder: Mapping[str, Any] | None, wait: float
             ) -> tuple[_Claim | None, bool]:
    """(the locked claim at `path`, whether this call created it). With a
    `holder`, a missing claim is created whole for it; without one, a missing
    claim is (None, False)."""
    deadline = time.monotonic() + wait
    created = False
    while True:
        if holder is not None and not os.path.lexists(path):
            created = _create_claim(path, holder) or created
        fd: int | None = None
        try:
            fd = _open_claim(path, False)
        except FileNotFoundError:
            if holder is None:
                return None, False
            created = False  # removed again before it could be held
        except PermissionError:
            fd = None  # being removed by its holder; retry
        if fd is not None:
            if _try_lock(fd):
                if _same_file(fd, path):
                    return _Claim(path, fd), created
                _unlock(fd)
            os.close(fd)
            if holder is None and not os.path.lexists(path):
                return None, False
        if time.monotonic() >= deadline:
            raise ClaimBusy(f"{path} is held by another process")
        time.sleep(0.05)


def _attempt_markers(claim_file: Path) -> list[tuple[Path, int, int]]:
    """(marker, pid, created) of every later attempt recorded beside the claim."""
    prefix = claim_file.name + ATTEMPT_INFIX
    try:
        names = sorted(os.listdir(claim_file.parent))
    except FileNotFoundError:
        return []
    found = []
    for name in names:
        if not _has_prefix(name, prefix):
            continue
        pid, _, created = name[len(prefix):].partition("-")
        if pid.isdigit() and created.isdigit():
            found.append((claim_file.parent / name, int(pid), int(created)))
    return found


def _claim_debris(claim_file: Path) -> list[Path]:
    """The claim's own satellites: attempt markers, private files of claim
    creations that died before their rename, and its confirmation (with the
    private file of a confirmation that died before its rename)."""
    pattern = re.compile(re.escape(claim_file.name)
                         + r"(?:" + re.escape(ATTEMPT_INFIX) + r"\d+-\d+|"
                         + r"(?:" + re.escape(CONFIRMED_SUFFIX) + r")?\.\d+\.tmp|"
                         + re.escape(CONFIRMED_SUFFIX) + r")", _NAME_FLAGS)
    try:
        names = sorted(os.listdir(claim_file.parent))
    except FileNotFoundError:
        return []
    return [claim_file.parent / name for name in names if pattern.fullmatch(name)]


def _mark_attempt(claim_file: Path, me: Mapping[str, int]) -> None:
    """Record this retry's process beside the claim; its name is all of it, so
    a death while creating it still leaves a complete marker."""
    marker = claim_file.with_name(f"{claim_file.name}{ATTEMPT_INFIX}{me['pid']}-{me['created']}")
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return
    os.close(fd)


def _confirmation(claim_file: Path) -> Path:
    return claim_file.with_name(claim_file.name + CONFIRMED_SUFFIX)


def _confirmation_of(data: bytes) -> dict[str, str]:
    return {"schema": SCHEMA_CONFIRMATION, "claim_sha256": hashlib.sha256(data).hexdigest()}


def _confirmed(claim_file: Path, data: bytes | None) -> bool:
    """True only when `<claim>.owned` confirms the claim whose bytes are `data`,
    the claim now at the path. A confirmation left by an earlier claim, an empty
    or damaged one, or none at all counts as absent (WO-206-A3b6 MUST 1)."""
    return data is not None and _json_dict(_confirmation(claim_file)) == _confirmation_of(data)


def _confirm(claim_file: Path, data: bytes) -> None:
    """Make the run's ownership of the path durable, for the claim whose bytes
    are `data`: written only after the attempt's occupancy check passed under
    the claim, whole (a private file renamed into place), and naming that claim.
    A stray confirmation of an earlier claim is removed first, under the claim."""
    if _confirmed(claim_file, data):
        return
    confirmation = _confirmation(claim_file)
    if os.path.lexists(confirmation):
        os.unlink(confirmation)  # an earlier claim's; this attempt checked occupancy
    temporary = confirmation.with_name(f"{confirmation.name}.{os.getpid()}.tmp")
    try:
        with open(temporary, "wb") as handle:
            handle.write((json.dumps(_confirmation_of(data), sort_keys=True) + "\n").encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "nt":
            os.rename(temporary, confirmation)  # MoveFileEx without REPLACE_EXISTING
        else:
            os.link(temporary, confirmation)
    finally:
        if os.path.lexists(temporary):
            temporary.unlink()


def _traces_gone(claim_file: Path, mine: bytes, pid: int) -> bool:
    """Whether everything a producer may have created for the path is observed
    gone: the claim it created (its bytes are `mine`), the private files of its
    claim and its confirmation, and a confirmation of its claim. A claim or
    confirmation that cannot be read is never "gone" (WO-206-A3b6 MUST 2)."""
    confirmation = _confirmation(claim_file)
    for private in (claim_file.with_name(f"{claim_file.name}.{pid}.tmp"),
                    confirmation.with_name(f"{confirmation.name}.{pid}.tmp")):
        if os.path.lexists(private):
            return False
    try:
        if claim_file.read_bytes() == mine:
            return False
    except FileNotFoundError:
        pass
    except OSError:
        return False
    if os.path.lexists(confirmation):
        found = _json_dict(confirmation)
        if found is None or found == _confirmation_of(mine):
            return False
    return True


def _live_attempt(claim_file: Path, holder: Mapping[str, Any],
                  me: Mapping[str, int], settle: _Settle) -> int | None:
    """The pid of a recorded process of an earlier attempt that still exists:
    the claim's holder or a retry's marker. The asking process holds the claim
    now, so it is no earlier writer of the path. When every recorded earlier
    process has ended, `settle` waits once for the members of their attempt
    jobs (permanent named residual)."""
    recorded = [(int(holder["pid"]), int(holder["created"]))]
    recorded += [(pid, created) for _, pid, created in _attempt_markers(claim_file)]
    earlier = [item for item in recorded if item != (me["pid"], me["created"])]
    for pid, created in earlier:
        if process_exists(pid, created):
            return pid
    if earlier:
        settle()
    return None


# --- registration ------------------------------------------------------------


def registry_directory(common: Path) -> Path:
    return common / REGISTRY_RELATIVE


def run_registry(common: Path, run_id: str) -> Path:
    return registry_directory(common) / safe_run(run_id)


def _note_file(registry: Path, kind: str, anchor: Path) -> Path:
    key = hashlib.sha256(os.path.normcase(str(_absolute(anchor))).encode("utf-8")).hexdigest()
    return registry / f"{kind}-{key[:24]}.json"


def _register(common: Path, run_id: str, kind: str, anchor: Path, batch_id: str | None) -> bool:
    """Write the run's durable note for `anchor`; True when this call wrote it."""
    registry = run_registry(common, run_id)
    if _json_dict(registry / REGISTRATION_FILE) is None:
        _write_durable(registry / REGISTRATION_FILE,
                       {"schema": SCHEMA_REGISTRATION, "run_id": run_id})
    note = _note_file(registry, kind, anchor)
    if _json_dict(note) is not None:
        return False
    _write_durable(note, {"schema": SCHEMA_NOTE, "run_id": run_id, "kind": kind,
                          "anchor": str(_absolute(anchor)), "batch_id": batch_id})
    return True


def _unregister(common: Path, run_id: str, kind: str, anchor: Path) -> None:
    """A refused producer takes back the note it wrote itself."""
    try:
        _note_file(run_registry(common, run_id), kind, anchor).unlink()
    except FileNotFoundError:
        pass


def _notes(registry: Path) -> list[Path]:
    try:
        names = sorted(os.listdir(registry))
    except FileNotFoundError:
        return []
    return [registry / name for name in names
            if name.endswith(".json") and name.split("-", 1)[0] in KINDS]


# --- run facts ---------------------------------------------------------------


def _active_state(common: Path) -> dict[str, Any] | None:
    path = common / CONTROL_STATE_FILENAME
    if not os.path.lexists(path):
        return None
    value = _json_dict(path)
    # Unreadable is not absent: a slot held by an unknown run.
    return value if value is not None else {"run_id": None}


def _terminal_phase(common: Path, run_id: str, active: Mapping[str, Any] | None
                    ) -> tuple[str | None, str, dict[str, Any] | None]:
    """(phase, '', archive) for a terminal, unowned integrate run; else (None, why, None)."""
    if active is not None and active.get("run_id") in (run_id, None):
        return None, ("the run still holds the control state" if active.get("run_id")
                      else "the control state is unreadable"), None
    archive = _json_dict(common / CONTROL_ARCHIVE_DIR / (safe_run(run_id) + ".json"))
    if archive is None:
        return None, "no readable archive of the run", None
    if archive.get("run_id") != run_id or archive.get("operation_kind") != KIND_INTEGRATE:
        return None, "the archive is not this integrate run", None
    if archive.get("phase") not in TERMINAL_PHASES:
        return None, f"the archived phase {archive.get('phase')!r} is not terminal", None
    return str(archive["phase"]), "", archive


@dataclass
class _RunFacts:
    """What the archive binds: the source of a run's plan digest, batches and paths."""

    run_id: str
    plan_path: Path | None
    plan_digest: str | None
    payload_root: Path | None
    batches: dict[str, Path | None]  # batch id -> conventional receipt path
    bundle: Path | None

    @classmethod
    def from_archive(cls, run_id: str, archive: Mapping[str, Any]) -> _RunFacts:
        payload = archive.get(KIND_INTEGRATE) or {}
        plan = payload.get("plan") or {}
        root = payload.get("payload_root") or (
            str(Path(plan["path"]).parent) if plan.get("path") else "")
        payload_root = _absolute(root) if root else None
        batches: dict[str, Path | None] = {}
        for item in payload.get("batches") or []:
            batch_id = str(item.get("id") or "")
            if not batch_id:
                continue
            recorded = item.get("receipt")
            if recorded:
                batches[batch_id] = _absolute(recorded)
            elif payload_root is not None:
                batches[batch_id] = payload_root / (RECEIPT_PREFIX + safe_run(batch_id) + ".json")
            else:
                batches[batch_id] = None
        recorded_bundle = payload.get("bundle")
        return cls(run_id, _absolute(plan["path"]) if plan.get("path") else None,
                   plan.get("plan_digest") or None, payload_root, batches,
                   _absolute(recorded_bundle) if isinstance(recorded_bundle, str) and recorded_bundle
                   else None)

    @property
    def run_directory(self) -> Path | None:
        if self.payload_root is not None and self.payload_root.name == safe_run(self.run_id):
            return self.payload_root
        return None

    def batch_of(self, kind: str, anchor: Path, batch_id: str | None) -> tuple[str | None, str]:
        """The batch an artifact belongs to, or why the archive disagrees."""
        if kind == KIND_TEMP:
            if anchor.parent.parent.name != T3_TEMP_ROOT:
                return None, "the note's anchor is not a T3 basetemp path"
            prefix, _, token = anchor.name.partition("-")
            if prefix != run_token(self.run_id):
                return None, "the basetemp is not named by the run's token"
            for known in self.batches:
                if known.partition(":")[2] == token and batch_id in (None, known):
                    return known, ""
            return None, "the basetemp names no batch of the run"
        if kind == KIND_RECEIPT:
            if batch_id in self.batches:
                return batch_id, ""
            return None, "the receipt's batch is not a batch of the run"
        return None, ""

    def agrees(self, kind: str, anchor: Path, batch_id: str | None) -> str:
        """'' when the archive binds `anchor` to this run, else why not."""
        if kind in (KIND_TEMP, KIND_RECEIPT):
            return self.batch_of(kind, anchor, batch_id)[1]
        if kind == KIND_PLAN:
            if self.plan_path is not None and not _same_path(self.plan_path, anchor):
                return "the plan path is not the run's recorded plan"
            return ""
        if kind == KIND_BUNDLE:
            if self.bundle is not None and not _same_path(self.bundle, anchor):
                return "the bundle path is not the run's recorded bundle"
            return ""
        return f"unknown artifact kind {kind!r}"


# --- artifact groups ---------------------------------------------------------


@dataclass
class Outcome:
    run_id: str
    result: str
    reason: str = ""
    removed: list[str] = field(default_factory=list)
    residue: list[tuple[str, str]] = field(default_factory=list)
    #: Left in place because it is proven not the run's; never a reason to retry.
    kept: list[tuple[str, str]] = field(default_factory=list)

    def keep(self, path: Path | str, reason: str) -> None:
        self.residue.append((str(path), reason))


def _listing(directory: Path, outcome: Outcome) -> list[Path] | None:
    if not os.path.lexists(directory):
        return []
    if _is_link(directory) or not directory.is_dir():
        outcome.keep(directory, "the artifact's directory is a link or not a directory; not entered")
        return None
    try:
        return [directory / name for name in sorted(os.listdir(directory))]
    except OSError as error:
        outcome.keep(directory, f"the artifact's directory is unreadable: {type(error).__name__}")
        return None


def _written_since(path: Path, since_ns: int) -> bool:
    try:
        return path.lstat().st_mtime_ns >= since_ns
    except OSError:
        return False


def _group_members(kind: str, anchor: Path, holder: Mapping[str, Any], outcome: Outcome
                   ) -> list[Path] | None:
    """Every path of the artifact group that the claim's holder produced.

    The anchor and its named companions are the holder's by its claim; a partial
    atomic write (`.<pid>.tmp`) only if written while the claim was the holder's;
    a set-aside receipt only by the holder's run id in its name. None when a
    directory that must be read cannot be (named in `outcome`).

    "While the claim was the holder's" compares file-system times: the partial
    write's against the claim file's own, never against the holder's
    `acquired_ns`. The file system stamps times from a coarser clock than
    `time.time_ns()`, so a write made just after the claim can carry a time
    before `acquired_ns`; the claim file, written once and never rewritten, is
    stamped by the same clock as every later write beside it.
    """
    claim_file = claim_path(anchor)
    try:
        since = claim_file.lstat().st_mtime_ns
    except OSError as error:
        outcome.keep(claim_file, f"the claim's file time cannot be read: {type(error).__name__}")
        return None
    if kind == KIND_TEMP:
        trace_dir = anchor.parent  # the trace group lies beside the basetemp
        trace = anchor.name + ".nodeids"
        entries = _listing(trace_dir, outcome)
        if entries is None:
            return None
        members = [anchor]
        for path in entries:
            if not _has_prefix(path.name, trace):
                continue
            rest = path.name[len(trace):]
            if not _TRACE_COMPANION.fullmatch(rest):
                continue
            if rest.endswith(".tmp") and not _written_since(path, since):
                continue
            members.append(path)
        return members
    names = [anchor.name]
    if kind == KIND_RECEIPT:
        names += [anchor.with_suffix(".output.txt").name, anchor.with_suffix(".timing.json").name]
    entries = _listing(anchor.parent, outcome)
    if entries is None:
        return None
    aside = re.compile(re.escape(anchor.name) + r"\.watchdog-killed-\d{8}T\d{9}Z-"
                       + re.escape(safe_run(str(holder.get("run_id")))), _NAME_FLAGS)
    members = []
    for path in entries:
        if any(_same_name(path.name, name) for name in names):
            members.append(path)
        elif any(re.fullmatch(re.escape(name) + r"\.\d+\.tmp", path.name, _NAME_FLAGS)
                 for name in names):
            if _written_since(path, since):
                members.append(path)
        elif kind == KIND_RECEIPT and aside.fullmatch(path.name):
            members.append(path)
    return members


def _delete(path: Path, outcome: Outcome, *, basetemp: bool) -> None:
    """Remove one member of a group the run owns. Only the run's own basetemp
    is removed recursively; every other member must be a regular file, and a
    link, a directory or any other type where a file is expected is kept."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    except OSError as error:
        outcome.keep(path, f"cannot be inspected: {type(error).__name__}")
        return
    if _is_link(path):
        outcome.keep(path, "is a link; left as found")
        return
    if basetemp and not stat.S_ISDIR(mode):
        outcome.keep(path, "is not a directory where the run's basetemp is expected; left as found")
        return
    if not basetemp and not stat.S_ISREG(mode):
        outcome.keep(path, "is a directory or other non-file where a file is expected; left as found")
        return
    try:
        if basetemp:
            from .integration import _remove_basetemp

            _remove_basetemp(path)
        else:
            try:
                path.unlink()
            except PermissionError:
                os.chmod(path, stat.S_IWRITE)
                path.unlink()
    except OSError as error:
        outcome.keep(path, f"could not be removed: {type(error).__name__}")
        return
    if os.path.lexists(path):
        outcome.keep(path, "still present after removal")
    else:
        outcome.removed.append(str(path))


def _delete_group(kind: str, anchor: Path, holder: Mapping[str, Any], outcome: Outcome) -> bool:
    """Delete the holder's group, then observe the path again; True only when
    nothing the claim gives the run is left there. Files beside it that the
    claim does not give the run (another run's set-aside copy, a partial write
    older than the claim) are not the run's: they stay, as in WO-206-A3b3, and
    the next producer at the path refuses them as unclaimed."""
    before = len(outcome.residue)
    members = _group_members(kind, anchor, holder, outcome)
    if members is None:
        return False
    for path in members:
        _delete(path, outcome, basetemp=kind == KIND_TEMP and path == anchor)
    if len(outcome.residue) != before:
        return False
    again = Outcome(outcome.run_id, outcome.result)
    left = _group_members(kind, anchor, holder, again)
    if left is None:
        outcome.residue.extend(again.residue)
        return False
    left = [path for path in left if os.path.lexists(path)]
    for path in left:
        outcome.keep(path, "is still present after its removal was observed")
    return not left


# --- producers ---------------------------------------------------------------


def _missing_parents(path: Path) -> list[Path]:
    missing = []
    parent = path.parent
    while not os.path.lexists(parent) and parent != parent.parent:
        missing.append(parent)
        parent = parent.parent
    return missing  # deepest first


def _present(kind: str, anchor: Path) -> list[Path]:
    """Everything of the artifact group that lies at the path now, whoever wrote
    it: the anchor, its companions, partial writes of any age and, for a
    receipt, every set-aside copy. Raises OSError when the directory cannot be
    read, which is never "nothing is there"."""
    try:
        entries = sorted(os.listdir(anchor.parent))
    except FileNotFoundError:
        return []
    if kind == KIND_TEMP:
        trace = anchor.name + ".nodeids"
        return [anchor.parent / name for name in entries
                if _same_name(name, anchor.name)
                or (_has_prefix(name, trace) and _TRACE_COMPANION.fullmatch(name[len(trace):]))]
    names = [anchor.name]
    if kind == KIND_RECEIPT:
        names += [anchor.with_suffix(".output.txt").name, anchor.with_suffix(".timing.json").name]
    group = re.compile("|".join(re.escape(name) + r"(?:\.\d+\.tmp)?" for name in names)
                       + (r"|" + re.escape(anchor.name) + r"\.watchdog-killed-.+"
                          if kind == KIND_RECEIPT else ""), _NAME_FLAGS)
    return [anchor.parent / name for name in entries if group.fullmatch(name)]


@contextmanager
def produce(repo_root: Path, kind: str, anchor: Path, authorize: Callable[[], str],
            *, batch_id: str | None = None, common: Path | None = None,
            wait: float = CLAIM_WAIT_SECONDS) -> Iterator[str]:
    """Hold the claim on `anchor` for the whole production; yields the run id.

    `authorize` proves that the active control state is the invocation's own run
    and returns that run id: once to know whose claim to create, and again under
    the claim. A path claimed by another run, or holding files without a claim,
    is refused: T3 paths are run-specific, so neither is ever this run's to take.
    A retry of the same run keeps the claim as it is and is refused while a
    recorded process of an earlier attempt still exists; a claim is reused only
    for the same run, kind and batch. An empty or damaged
    claim is replaced only when nothing of its group is present. Nothing is
    produced unless the registration note is durable first. Refusals are
    ContractError, and leave the claim as it was (or, a claim this call created,
    removed). `common` is the Git common dir whose control state `authorize`
    reads; resolved from `repo_root` when not given.
    """
    if kind not in KINDS:
        raise ContractError(f"unknown T3 artifact kind {kind!r}")
    anchor = _absolute(anchor)
    if common is None:
        try:
            common = common_directory(repo_root)
        except CleanupError as error:
            raise ContractError(str(error)) from error
    run_id = authorize()
    claim_file = claim_path(anchor)
    created_dirs = _missing_parents(claim_file)
    # The note comes first (MUST 1, WO-206-A3b5): whatever this producer leaves
    # at the path from here on -- a claim, its private file, a confirmation --
    # some sweep finds through it. A refused producer takes back a note it wrote.
    noted = _register(common, run_id, kind, anchor, batch_id)
    me = process_identity()
    holder = {"schema": SCHEMA_CLAIM, "run_id": run_id, "kind": kind, "batch_id": batch_id,
              "acquired_ns": time.time_ns(), **me}
    mine = _claim_bytes(holder)
    try:
        claim, fresh, previous = _take_claim(kind, anchor, claim_file, holder, wait)
    except BaseException:
        # MUST 2 (WO-206-A3b6): the note goes only with nothing of this producer
        # left at the path, a claim it may have created included.
        if noted and _traces_gone(claim_file, mine, me["pid"]):
            _unregister(common, run_id, kind, anchor)
        raise
    try:
        try:
            if authorize() != run_id:
                raise ContractError(f"T3 artifact {anchor}: the run changed while its claim was "
                                    "taken; nothing was produced")
            if not fresh:
                assert previous is not None
                if previous["run_id"] != run_id:
                    raise ContractError(
                        f"T3 artifact {anchor} is claimed by run {previous['run_id']}; a T3 "
                        "path is never shared between runs; nothing was produced")
                if previous.get("kind") != kind or previous.get("batch_id") != batch_id:
                    # MUST 3 (WO-206-A3b6): a claim gives the path to one artifact
                    # of one batch; another artifact never produces under it.
                    raise ContractError(
                        f"T3 artifact {anchor} is claimed for {previous.get('kind')} of batch "
                        f"{previous.get('batch_id')!r}, not {kind} of batch {batch_id!r}; "
                        "nothing was produced")
                live = _live_attempt(claim_file, previous, me, _Settle())
                if live is not None:
                    raise ContractError(
                        f"T3 artifact {anchor}: process {live} of an earlier attempt of run "
                        f"{run_id} still exists; nothing was produced")
            present = claim.data()
            if fresh or not _confirmed(claim_file, present):
                # A claim alone never gives the run what lies at the path: until
                # an attempt confirmed it, every attempt checks occupancy again.
                occupied = _present(kind, anchor)
                if occupied:
                    raise ContractError(
                        f"T3 artifact {anchor} already holds {len(occupied)} file(s) that no "
                        f"claim gives to a run (first: {occupied[0].name}); nothing was produced")
            if not fresh:
                _mark_attempt(claim_file, me)
            _confirm(claim_file, present)
        except BaseException:
            _withdraw(claim, fresh, created_dirs)
            # The note goes only with nothing of this producer left at the path.
            if noted and _traces_gone(claim_file, mine, me["pid"]):
                _unregister(common, run_id, kind, anchor)
            raise
        yield run_id
    finally:
        claim.release()


def _take_claim(kind: str, anchor: Path, claim_file: Path, holder: Mapping[str, Any],
                wait: float) -> tuple[_Claim, bool, dict[str, Any] | None]:
    """(locked claim, created by this call, its holder when it was there)."""
    for _ in range(2):
        try:
            claim, fresh = _acquire(claim_file, holder=holder, wait=wait)
        except ClaimBusy as error:
            raise ContractError(f"T3 artifact {anchor} is in use by another process; "
                                "nothing was produced") from error
        assert claim is not None
        state, previous = claim.state()
        if fresh or state == CLAIM_VALID:
            return claim, fresh, previous
        try:
            occupied = _present(kind, anchor)
        except OSError as error:
            claim.release()
            raise ContractError(f"T3 artifact {anchor}: its directory cannot be read "
                                f"({type(error).__name__}); nothing was produced") from error
        if occupied:
            claim.release()
            raise ContractError(
                f"T3 artifact {anchor} has a{'n' if state == CLAIM_EMPTY else ''} {state} claim "
                f"beside {len(occupied)} file(s) of its group (first: {occupied[0].name}); "
                "whose they are is unclear; nothing was produced")
        claim.remove()  # nothing of its group lies there: no producer wrote under it
    raise ContractError(f"T3 artifact {anchor}: its claim could not be replaced; nothing was produced")


def _withdraw(claim: _Claim, fresh: bool, created: list[Path]) -> bool:
    """A refused producer leaves nothing: a claim it created, and directories it
    created for it, go, with a confirmation of that claim (WO-206-A3b6); an
    earlier holder's claim stays as it was. True when the claim this call
    created and its confirmation are observed gone."""
    if not fresh:
        claim.release()
        return False
    try:
        data = claim.data()
        if _confirmed(claim.path, data):
            os.unlink(_confirmation(claim.path))
        claim.remove()
    except OSError:
        claim.release()
        return False
    if os.path.lexists(claim.path) or _confirmed(claim.path, data):
        return False
    for directory in created:
        try:
            directory.rmdir()
        except OSError:
            break
    return True


# --- cleanup -----------------------------------------------------------------


class _Sweep:
    def __init__(self, common: Path, run_id: str, archive: Mapping[str, Any],
                 settle: _Settle | None = None) -> None:
        self.common = common
        self.run_id = run_id
        self.registry = run_registry(common, run_id)
        self.facts = _RunFacts.from_archive(run_id, archive)
        self.outcome = Outcome(run_id, PENDING)
        self.settle = settle if settle is not None else _Settle()

    def _note(self, note_file: Path) -> None:
        note = _json_dict(note_file)
        if note is None:
            if os.path.lexists(note_file):
                self.outcome.keep(note_file, "unreadable artifact note; nothing of it was deleted")
            return  # gone: a concurrent cleaner finished it
        kind = str(note.get("kind"))
        if note.get("run_id") != self.run_id or kind not in KINDS or not note.get("anchor"):
            self.outcome.keep(note_file, "foreign or malformed artifact note; nothing of it was deleted")
            return
        anchor = _absolute(str(note["anchor"]))
        noted_batch = note.get("batch_id")
        disagreement = self.facts.agrees(kind, anchor, noted_batch)
        if disagreement:
            self.outcome.keep(anchor, f"not deleted: {disagreement}")
            return
        claim_file = claim_path(anchor)
        try:
            claim, _ = _acquire(claim_file, holder=None, wait=0)
        except ClaimBusy:
            self.outcome.keep(anchor, "in use by a running producer")
            return
        before = len(self.outcome.residue)  # this group's residue, not the run's so far
        try:
            state, holder = claim.state() if claim is not None else (CLAIM_ABSENT, None)
            if holder is not None and holder["run_id"] != self.run_id:
                if self._unsettled(kind, anchor, f"the claim names run {holder['run_id']}"):
                    return
                # Nothing of the group is there; the claim is that run's, and that
                # run's own note answers for it.
                self.outcome.kept.append((str(claim_file), f"claimed by run {holder['run_id']}, "
                                          "not this run; left as found"))
                self._done(note_file)
                return
            if holder is not None and (holder.get("kind") != kind
                                       or holder.get("batch_id") != noted_batch):
                # MUST 3 (WO-206-A3b6): the claim is the run's, but for another
                # artifact or batch than this note's: ownership is unclear.
                why = (f"the claim is for {holder.get('kind')} of batch "
                       f"{holder.get('batch_id')!r}, not this note's {kind} of batch {noted_batch!r}")
                if self._unsettled(kind, anchor, why):
                    return
                self.outcome.kept.append((str(claim_file), f"{why}; left as found"))
                self._done(note_file)
                return
            if holder is None:
                # Absent, empty or damaged: settled only when observed gone.
                if self._unsettled(kind, anchor, f"the claim is {state}"):
                    return
            else:
                live = _live_attempt(claim_file, holder, process_identity(), self.settle)
                if live is not None:
                    self.outcome.keep(anchor, f"process {live} of an attempt of the run still exists")
                    return
                if not _confirmed(claim_file, claim.data() if claim is not None else None):
                    # No attempt confirmed the path as the run's: what lies there is
                    # not the run's to delete (MUST 1, WO-206-A3b5).
                    if self._unsettled(kind, anchor, "the run never confirmed the path as its own"):
                        return
                elif not _delete_group(kind, anchor, holder, self.outcome):
                    return
            self._clear_debris(claim_file)  # markers, private files, confirmation
            if len(self.outcome.residue) != before:
                return
            if claim is not None:
                claim.remove()
        except OSError as error:
            self.outcome.keep(claim_file, f"cleanup step failed: {type(error).__name__}: {error}")
            return
        finally:
            if claim is not None:
                claim.release()
        # MUST 2: the note goes only when the claim and everything beside it are
        # observed gone, in every branch.
        left = [path for path in (claim_file, *_claim_debris(claim_file)) if os.path.lexists(path)]
        for path in left:
            self.outcome.keep(path, "is still present after its removal was observed")
        if not left:
            self._done(note_file)

    def _unsettled(self, kind: str, anchor: Path, why: str) -> bool:
        """True (and reported) when anything of the group lies at the path."""
        try:
            present = _present(kind, anchor)
        except OSError as error:
            self.outcome.keep(anchor.parent, f"{why} and the directory cannot be read: "
                              f"{type(error).__name__}")
            return True
        for path in present:
            self.outcome.keep(path, f"{why}; nothing of the group was deleted")
        return bool(present)

    def _clear_debris(self, claim_file: Path) -> None:
        for path in _claim_debris(claim_file):
            _delete(path, self.outcome, basetemp=False)

    def _done(self, note_file: Path) -> None:
        try:
            note_file.unlink()
        except FileNotFoundError:
            pass

    def sweep(self) -> Outcome:
        registration = _json_dict(self.registry / REGISTRATION_FILE)
        if registration is None or registration.get("run_id") != self.run_id:
            # The obligation itself cannot be read: the run is never finished
            # from here, and every later sweep reports it again.
            self.outcome.keep(self.registry / REGISTRATION_FILE,
                              "unreadable or foreign registration of the run")
        for note_file in _notes(self.registry):
            self._note(note_file)
        directory = self.facts.run_directory
        if directory is not None and os.path.lexists(directory) and not self.outcome.residue:
            if _is_link(directory) or not directory.is_dir():
                self.outcome.keep(directory, "run directory is a link or not a directory")
            else:
                try:
                    directory.rmdir()  # only when empty; never recursive
                    self.outcome.removed.append(str(directory))
                except OSError:
                    # Every artifact of the run is gone and proven gone, so what
                    # is left is not the run's: the directory stays for it.
                    names = sorted(os.listdir(directory))
                    self.outcome.kept.append((str(directory), f"holds {len(names)} entries not "
                                              f"registered to the run: {', '.join(names[:5])}"))
        if self.outcome.residue:
            self.outcome.result = INCOMPLETE
            return self.outcome
        return self._remove_registry()

    def _remove_registry(self) -> Outcome:
        try:
            (self.registry / REGISTRATION_FILE).unlink()
        except FileNotFoundError:
            pass
        try:
            self.registry.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            names = sorted(os.listdir(self.registry))
            self.outcome.keep(self.registry, f"registration directory still holds {', '.join(names[:5])}")
            self.outcome.result = INCOMPLETE
            return self.outcome
        self.outcome.result = COMPLETE
        return self.outcome


def clean_run(common: Path, run_id: str, *, sweep_diagnostics: bool,
              settle: _Settle | None = None) -> Outcome:
    if not os.path.lexists(run_registry(common, run_id)):
        # Every producer registers before it produces: an unregistered run has no
        # T3 artifact (none was produced, or its cleanup completed).
        return Outcome(run_id, COMPLETE, "no T3 artifact is registered for the run")
    phase, why, archive = _terminal_phase(common, run_id, _active_state(common))
    if phase is None or archive is None:
        return Outcome(run_id, PENDING, why)
    if phase == ABORTED and not sweep_diagnostics:
        # The terminal pass of an ABORTED run removes nothing: all of it stays for
        # diagnosis until the next T3's sweep removes it.
        return Outcome(run_id, DIAGNOSTICS_KEPT,
                       "an aborted run's artifacts stay until the next T3")
    return _Sweep(common, run_id, archive, settle).sweep()


def registered_runs(common: Path) -> list[tuple[str, str | None]]:
    """(registration directory name, run id) of every registered run; the run id
    is None where the registration cannot be read or does not match its name."""
    directory = registry_directory(common)
    try:
        names = sorted(os.listdir(directory))
    except FileNotFoundError:
        return []
    runs: list[tuple[str, str | None]] = []
    for name in names:
        if not (directory / name).is_dir() or _is_link(directory / name):
            continue
        registration = _json_dict(directory / name / REGISTRATION_FILE)
        run_id = registration.get("run_id") if registration is not None else None
        if not isinstance(run_id, str) or safe_run(run_id) != name:
            run_id = None
        runs.append((name, run_id))
    return runs


def run(repo_root: Path, *, run_id: str | None = None) -> list[Outcome]:
    """`run_id`: that run's own cleanup at its terminal command. None: the next
    T3's sweep of every other registered run, diagnostics included."""
    repo_root = _absolute(repo_root)
    common = common_directory(repo_root)
    if run_id is not None:
        return [clean_run(common, run_id, sweep_diagnostics=False)]
    active = _active_state(common)
    outcomes = []
    settle = _Settle()  # one wait per cleanup invocation
    for name, item in registered_runs(common):
        if item is None:
            # Unreadable: nothing of it is deleted, and it is found again by
            # every later sweep until someone reads it.
            unreadable = Outcome(name, INCOMPLETE, "the run's registration cannot be read")
            unreadable.keep(registry_directory(common) / name / REGISTRATION_FILE,
                            "unreadable registration; nothing of the run was deleted")
            outcomes.append(unreadable)
        elif active is None or item != active.get("run_id"):
            outcomes.append(clean_run(common, item, sweep_diagnostics=True, settle=settle))
    return outcomes


# --- the watchdog's set-aside and assemble's receipts --------------------------


def set_aside(common: Path, run_id: str, receipt: Path) -> Path:
    """Move a receipt a killed executor published out of the run's way, under
    the receipt's claim (MUST 8). Refused while the claim is held, when it is
    not this run's receipt claim for the batch the run's note names (WO-206-A3b6,
    as cleanup and assemble), and while a recorded process of the killed attempt
    still exists; nothing is moved then. `common` is the Git common dir that
    holds the run's registration."""
    anchor = _absolute(receipt)
    note = _json_dict(_note_file(run_registry(common, run_id), KIND_RECEIPT, anchor))
    if (note is None or note.get("run_id") != run_id or note.get("kind") != KIND_RECEIPT
            or not _same_path(str(note.get("anchor") or ""), anchor)):
        raise CleanupError(f"{anchor} is not registered to run {run_id} as a receipt; "
                           "nothing was moved")
    try:
        claim, _ = _acquire(claim_path(anchor), holder=None, wait=0)
    except ClaimBusy as error:
        raise CleanupError(f"the claim of {anchor} is held; nothing was moved") from error
    if claim is None:
        raise CleanupError(f"{anchor} has no claim; nothing was moved")
    try:
        state, holder = claim.state()
        if holder is None:
            raise CleanupError(f"the claim of {anchor} is {state}; nothing was moved")
        if holder["run_id"] != run_id:
            raise CleanupError(f"the claim of {anchor} names run {holder['run_id']}; nothing was moved")
        if holder.get("kind") != KIND_RECEIPT or holder.get("batch_id") != note.get("batch_id"):
            raise CleanupError(
                f"the claim of {anchor} is for {holder.get('kind')} of batch "
                f"{holder.get('batch_id')!r}, not the note's receipt of batch "
                f"{note.get('batch_id')!r}; nothing was moved")
        live = _live_attempt(claim.path, holder, process_identity(), _Settle())
        if live is not None:
            raise CleanupError(f"process {live} of the killed attempt still exists; nothing was moved")
        if not _confirmed(claim.path, claim.data()):
            raise CleanupError(f"no attempt confirmed {anchor} as the run's; nothing was moved")
        try:
            mode = anchor.lstat().st_mode
        except FileNotFoundError as error:
            raise CleanupError(f"{anchor} is not there; nothing was moved") from error
        if _is_link(anchor) or not stat.S_ISREG(mode):
            raise CleanupError(f"{anchor} is not a regular file; nothing was moved")
        now = time.time()
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(now)) + f"{int(now * 1000) % 1000:03d}Z"
        aside = anchor.with_name(f"{anchor.name}.watchdog-killed-{stamp}-{safe_run(run_id)}")
        os.rename(anchor, aside)  # never replaces an existing name
        return aside
    finally:
        claim.release()


def require_registered_receipt(common: Path, run_id: str, receipt: Path,
                               batches: Iterable[str]) -> str:
    """The batch of a receipt this run's own producer registered for a batch of
    `batches` and still claims; anything else is a ContractError (MUST 5)."""
    anchor = _absolute(receipt)
    note = _json_dict(_note_file(run_registry(common, run_id), KIND_RECEIPT, anchor))
    if (note is None or note.get("run_id") != run_id or note.get("kind") != KIND_RECEIPT
            or not _same_path(str(note.get("anchor") or ""), anchor)):
        raise ContractError(f"receipt {anchor} is not registered to run {run_id}; "
                            "no bundle was produced")
    batch_id = note.get("batch_id")
    if batch_id not in tuple(batches):
        raise ContractError(f"receipt {anchor} is registered for {batch_id!r}, not a batch of the "
                            "locked plan; no bundle was produced")
    try:
        claim, _ = _acquire(claim_path(anchor), holder=None, wait=0)
    except ClaimBusy as error:
        raise ContractError(f"receipt {anchor} is being written; no bundle was produced") from error
    if claim is None:
        raise ContractError(f"receipt {anchor} has no claim; no bundle was produced")
    try:
        state, holder = claim.state()
        confirmed = _confirmed(claim.path, claim.data())
    finally:
        claim.release()
    if (holder is None or holder["run_id"] != run_id or holder.get("kind") != KIND_RECEIPT
            or holder.get("batch_id") != batch_id):
        raise ContractError(f"receipt {anchor}: its claim is not run {run_id}'s for {batch_id} "
                            f"({state}); no bundle was produced")
    if not confirmed:
        raise ContractError(f"receipt {anchor}: no attempt confirmed the path as run {run_id}'s; "
                            "no bundle was produced")
    try:
        mode = anchor.lstat().st_mode
    except OSError as error:
        raise ContractError(f"receipt {anchor} cannot be read; no bundle was produced") from error
    if _is_link(anchor) or not stat.S_ISREG(mode):
        raise ContractError(f"receipt {anchor} is not a regular file; no bundle was produced")
    return str(batch_id)


def render(outcomes: list[Outcome]) -> list[str]:
    lines = []
    for item in outcomes:
        line = (f"T3_CLEANUP={item.result} run={item.run_id} removed={len(item.removed)}"
                f" residue={len(item.residue)}")
        if item.reason:
            line += f" ({item.reason})"
        lines.append(line)
        lines.extend(f"T3_CLEANUP_RESIDUE={path} ({reason})" for path, reason in item.residue)
        lines.extend(f"T3_CLEANUP_KEPT={path} ({reason})" for path, reason in item.kept)
    return lines


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    running = sub.add_parser("run")
    running.add_argument("--repo-root", required=True, type=Path)
    scope = running.add_mutually_exclusive_group(required=True)
    scope.add_argument("--run-id")
    scope.add_argument("--pending", action="store_true")
    moving = sub.add_parser("set-aside")
    moving.add_argument("--repo-root", required=True, type=Path)
    moving.add_argument("--run-id", required=True)
    moving.add_argument("--receipt", required=True, type=Path)
    arguments = parser.parse_args(argv)
    if arguments.command == "set-aside":
        try:
            aside = set_aside(common_directory(arguments.repo_root), arguments.run_id,
                              arguments.receipt)
        except (CleanupError, OSError) as error:
            print(f"T3_SET_ASIDE_REFUSED={type(error).__name__}: {error}")
            return 2
        print(f"T3_SET_ASIDE={aside}")
        return 0
    try:
        outcomes = run(arguments.repo_root, run_id=arguments.run_id)
    except (CleanupError, OSError) as error:
        print(f"T3_CLEANUP_ERROR={type(error).__name__}: {error}")
        return 2
    for line in render(outcomes):
        print(line)
    return 1 if any(item.result == INCOMPLETE for item in outcomes) else 0


if __name__ == "__main__":
    sys.exit(_cli())
