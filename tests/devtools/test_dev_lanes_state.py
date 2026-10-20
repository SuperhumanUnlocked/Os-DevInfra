from tests.process_support import verified_product_pythonpath
"""State-machine matrix against disposable git repositories."""

import os
import shutil
import subprocess
import sys

import pytest

from tests.devtools.dev_lanes_harness import (
    _PWSH,
    _TOOL,
    EXIT_BLOCKED,
    EXIT_CONFLICT,
    EXIT_ILLEGAL,
    EXIT_OK,
    _git,
    _posix_sh,
    _posix_sh_env,
    _result_block,
)

pytestmark = [
    pytest.mark.process,
    pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"),
]


class TestHappyPath:
    def test_preflight_ok_on_a_clean_pushed_branch(self, lanes):
        r = lanes.run("preflight")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert "PREFLIGHT OK" in r.stdout

    def test_prepare_stages_a_candidate_and_locks(self, lanes):
        r = lanes.run("prepare")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        state = lanes.state()
        payload = lanes.payload()
        assert state["phase"] == "INTEGRATING"
        assert state["operation_kind"] == "integrate"
        assert payload["branch"] == lanes.branch
        assert payload["return_branch"] == lanes.branch
        assert state["state_hashes"]["head"] == lanes.sha("master")
        assert state["state_hashes"]["index_state"] == "MERGING"
        assert len(payload["candidate"]) == 64
        assert lanes.current_branch() == "master"
        assert "ancestry A" in r.stdout

    def test_release_after_operator_commit_clears_the_lock(self, lanes):
        lanes.run("prepare")
        lanes.run("verify")
        _git(lanes.repo, "commit", "--no-edit")  # the operator's step, not the tool's
        r = lanes.run("release")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert lanes.phase() == "IDLE"
        assert not lanes.state_path.exists()

    def test_status_reports_each_phase(self, lanes):
        assert "IDLE" in lanes.run("status").stdout
        lanes.run("prepare")
        assert "INTEGRATING" in lanes.run("status").stdout
        lanes.run("verify")
        assert "VERIFIED" in lanes.run("status").stdout


class TestPreconditions:
    def test_direct_plan_without_active_controller_creates_no_artifact(self, lanes):
        """Actual CLI + Git fingerprint: a clean developer checkout is not T3."""
        env = dict(os.environ, PYTHONPATH=verified_product_pythonpath(lanes.repo))
        entry = [str(lanes.canonical_python), "-m", "gepetto_devinfra.quality.integration"]
        probe = subprocess.run(
            [*entry, "fingerprint", "--repo-root", str(lanes.repo)],
            cwd=lanes.repo, env=env, capture_output=True, text=True, check=True,
        )
        output = lanes.repo.parent / "refused-evidence" / "plan.json"
        result = subprocess.run(
            [*entry, "plan", "--repo-root", str(lanes.repo),
             "--candidate", probe.stdout.strip(), "--execution-owner", "PL/Operator",
             "--policy", "require_full_pytest", "--master-ref", "master",
             "--output", str(output)],
            cwd=lanes.repo, env=env, capture_output=True, text=True,
        )
        assert result.returncode == EXIT_BLOCKED, result.stdout + result.stderr
        assert "RESULT=BLOCKED" in result.stdout
        assert "[BLOCKED]" in result.stderr
        assert not output.parent.exists()
        assert lanes.state() is None

    def test_dirty_worktree_is_blocked(self, lanes):
        lanes.write("feature.txt", "uncommitted edit\n")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "uncommitted changes" in r.stdout

    def test_unpushed_commits_are_blocked(self, lanes):
        lanes.write("more.txt", "not pushed\n")
        lanes.commit("unpushed")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "unpushed commit" in r.stdout

    def test_prepare_refuses_when_preflight_blocks(self, lanes):
        lanes.write("feature.txt", "dirty\n")
        r = lanes.run("prepare")
        assert r.returncode == EXIT_BLOCKED
        assert lanes.phase() == "IDLE"
        assert lanes.current_branch() == lanes.branch

    def test_hooks_path_must_be_activated(self, lanes):
        _git(lanes.repo, "config", "--unset", "core.hooksPath")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "core.hooksPath must equal .githooks" in r.stdout

    def test_both_hooks_must_be_present_and_usable(self, lanes):
        (lanes.repo / ".githooks" / "pre-push").unlink()
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "master guard missing: .githooks/pre-push" in r.stdout

class TestReturnBranchFreshness:
    def test_stale_return_fast_forwards_locally_then_requires_retry(
        self, linked_lanes
    ):
        remote_before = linked_lanes.sha(f"origin/{linked_lanes.return_branch}")
        linked_lanes.commit_on_master("new-master.txt", "new\n", "advance master")
        linked_lanes.sync_target_to_origin_master()

        first = linked_lanes.run("prepare")
        origin_master = linked_lanes.sha("origin/master")
        assert first.returncode == EXIT_BLOCKED, first.stdout + first.stderr
        assert "RETRY REQUIRED" in first.stdout
        assert "(not pushed)" in first.stdout
        assert f"{remote_before} -> {origin_master}" in first.stdout
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.sha("HEAD") == origin_master
        assert linked_lanes.sha(f"origin/{linked_lanes.return_branch}") == remote_before
        assert linked_lanes.state() is None
        assert not linked_lanes.evidence_paths()[0].exists()

        retry = linked_lanes.run("prepare")
        assert retry.returncode == EXIT_OK, retry.stdout + retry.stderr
        assert linked_lanes.current_branch() == "master"
        assert linked_lanes.phase() == "INTEGRATING"

    def test_divergent_return_blocks_without_mutation(self, linked_lanes):
        linked_lanes.write("return-only.txt", "return\n")
        linked_lanes.commit("return branch work")
        _git(linked_lanes.repo, "push")
        before = linked_lanes.sha("HEAD")
        linked_lanes.commit_on_master("master-only.txt", "master\n", "advance master")
        linked_lanes.sync_target_to_origin_master()

        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_BLOCKED
        assert "SYNC REQUIRED" in result.stdout
        assert "Operator command:" in result.stdout
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.sha("HEAD") == before
        assert linked_lanes.state() is None

class TestRunContention:
    def test_second_prepare_is_blocked_and_the_first_run_survives(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        before = lanes.state()
        r = lanes.run("prepare")
        assert r.returncode == EXIT_ILLEGAL
        assert lanes.state() == before

    def test_preflight_reports_an_active_run(self, lanes):
        lanes.run("prepare")
        lanes.run("abort")
        lanes.write_state(
            phase="INTEGRATING",
            payload_overrides={"lane": "other", "branch": "feature/other"},
        )
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "held by 'other'" in r.stdout

class TestControlStateLifecycle:
    """MUST 4: every command of a real integrate run, green on the control state.

    One run id threads through all of them -- that is what makes the operator's
    four separate invocations one auditable run rather than four events.
    """

    def test_the_whole_run_walks_one_control_state_and_ends_archived(self, lanes):
        idle = lanes.run("status")
        assert idle.returncode == EXIT_OK, idle.stdout + idle.stderr
        assert "PHASE_SOURCE: control state (absent)" in idle.stdout
        assert lanes.run("preflight").returncode == EXIT_OK

        prepared = lanes.run("prepare")
        assert prepared.returncode == EXIT_OK, prepared.stdout + prepared.stderr
        run_id = lanes.state()["run_id"]
        assert _result_block(prepared)["RUN_ID"] == run_id

        integrating = lanes.run("status")
        assert integrating.returncode == EXIT_OK
        assert f"RUN_ID: {run_id}" in integrating.stdout
        assert "OPERATION: integrate" in integrating.stdout
        assert "RUN_PHASE: INTEGRATING" in integrating.stdout
        assert "RUN_BOUND_INDEX_STATE: MERGING" in integrating.stdout

        verified = lanes.run("verify")
        assert verified.returncode == EXIT_OK, verified.stdout + verified.stderr
        block = _result_block(verified)
        assert block["RESULT"] == "PASS"
        assert block["RUN_ID"] == run_id
        _, bundle_path = lanes.evidence_paths()
        assert block["RECEIPT_PATH"] == str(bundle_path)
        assert lanes.state()["phase"] == "VERIFIED"
        assert lanes.state()["run_id"] == run_id

        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        released = lanes.run("release")
        assert released.returncode == EXIT_OK, released.stdout + released.stderr
        assert _result_block(released)["RUN_ID"] == run_id
        assert lanes.state() is None
        archived = list(lanes.archived_states().values())
        assert [(entry["run_id"], entry["phase"]) for entry in archived] == [
            (run_id, "RELEASED")
        ]

    def test_verify_does_not_need_the_plan_path_retyped(self, lanes):
        """The run recorded where its plan is; retyping it is the transcription
        vector this BL exists to close, so verify reads it instead of asking."""
        assert lanes.run("prepare").returncode == EXIT_OK
        plan_path, _ = lanes.evidence_paths()
        bundle_path = lanes.write_passing_bundle(plan_path)

        verified = lanes.raw_run(
            "verify",
            "-CanonicalPython", str(lanes.canonical_python),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )

        assert verified.returncode == EXIT_OK, verified.stdout + verified.stderr
        assert lanes.state()["phase"] == "VERIFIED"

    def test_a_verify_pointed_at_a_different_plan_is_refused(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        plan_path, _ = lanes.evidence_paths()
        bundle_path = lanes.write_passing_bundle(plan_path)
        decoy = plan_path.parent / "decoy-plan.json"
        decoy.write_text(plan_path.read_text(encoding="utf-8"), encoding="utf-8")

        verified = lanes.raw_run(
            "verify",
            "-CanonicalPython", str(lanes.canonical_python),
            "-EvidencePlanPath", str(decoy),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )

        assert verified.returncode == EXIT_BLOCKED, verified.stdout + verified.stderr
        assert "does not match the plan this run locked" in verified.stdout
        assert lanes.state()["phase"] == "INTEGRATING"

    def test_release_refuses_a_merge_of_the_wrong_target_tip(self, lanes):
        """D5 at the one pause point where HEAD is supposed to have moved: the
        binding is proven through the merge commit's parents, both of them."""
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        recorded = lanes.state()["state_hashes"]["target_tip"]
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        # Rewrite the merge with a second parent the run never verified.
        tree = lanes.sha("HEAD^{tree}")
        first = lanes.sha("HEAD^1")
        other = _git(
            lanes.repo, "commit-tree", tree, "-p", first, "-m", "unverified side",
        ).stdout.strip()
        forged = _git(
            lanes.repo, "commit-tree", tree, "-p", first, "-p", other, "-m", "forged",
        ).stdout.strip()
        _git(lanes.repo, "reset", "--soft", forged)

        released = lanes.run("release")

        assert released.returncode == EXIT_BLOCKED, released.stdout + released.stderr
        assert "second parent" in released.stdout
        assert recorded in released.stdout
        assert lanes.state()["phase"] == "VERIFIED"

class TestControlStateRewrite:
    """The rewrite primitive itself, on the platform that broke it.

    Windows keeps a handle open on a just-written file for a few milliseconds
    at a time, and the rewrite used ReplaceFile, whose unlink of the file being
    replaced is exactly what such a handle refuses. Two consecutive real
    `integrate start` runs died on it. These cases hold the repaired primitive
    to the three things the phase model rests on: a rewrite that repeats, a
    rewrite that fails leaving the previous run intact and saying so, and a
    retry budget narrow enough that it cannot hide anything else.
    """

    def _emit(self, result):
        """`KEY=value` lines the controller printed, for the assertions below."""
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        return dict(
            line.split("=", 1)
            for line in result.stdout.splitlines()
            if line.startswith("PROBE_")
        )

    def test_repeated_rewrites_stay_complete_and_current(self, lanes):
        """MUST 3. Two hundred consecutive rewrites of one acquired state, each
        one read back before the next is written. This is the case that fails
        against the old primitive: it needs only one refused unlink anywhere in
        the sequence, and the measured rate was better than one in ten."""
        lanes.write_state()
        result = lanes.drive_controller(
            "\n".join([
                "$state = Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json",
                "$torn = 0",
                "for ($i = 1; $i -le 200; $i++) {",
                "    $state.state_hashes.index_state = \"MARK-$i\"",
                "    Write-ControlState $state",
                "    $back = Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json",
                "    if ([string]$back.state_hashes.index_state -ne \"MARK-$i\") { $torn++ }",
                "    if ([string]$back.run_id -ne [string]$state.run_id) { $torn++ }",
                "}",
                "Write-Host \"PROBE_TORN=$torn\"",
            ])
        )

        probe = self._emit(result)
        assert probe["PROBE_TORN"] == "0", result.stdout + result.stderr
        assert lanes.state()["state_hashes"]["index_state"] == "MARK-200"
        assert lanes.staging_litter() == []

    def test_a_refused_rewrite_keeps_the_previous_run_and_names_itself(self, lanes):
        """MUST 2. A destination held open by a handle that does not share
        delete is the exact shape of the interference that broke the runs, and
        it is the one condition under which no primitive can succeed. So this
        is what a failed rewrite has to look like: the run that was already
        recorded is still there, unmodified and readable; nothing claims the
        rewrite happened; the staging file does not survive to be mistaken for
        state; and the message names the control state rather than whatever the
        caller happened to be doing at the time."""
        planted = lanes.write_state()
        result = lanes.drive_controller(
            "\n".join([
                "$state = Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json",
                "$state.phase = 'NEVER-LANDS'",
                # No FileShare.Delete: the rename cannot proceed while this lives.
                "$held = [System.IO.File]::Open($script:StatePath,",
                "    [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read,",
                "    [System.IO.FileShare]::Read)",
                "$failed = 'no'; $message = ''",
                "try { Write-ControlState $state }",
                "catch { $failed = 'yes'; $message = $_.Exception.Message }",
                "$held.Dispose()",
                "Write-Host \"PROBE_FAILED=$failed\"",
                "Write-Host \"PROBE_MESSAGE=$message\"",
                # The budget is spent, not the mechanism: once the handle is
                # gone the very next rewrite must land.
                "$state.phase = 'LANDS-AFTER'",
                "Write-ControlState $state",
                "Write-Host 'PROBE_AFTER=ok'",
            ])
        )

        probe = self._emit(result)
        assert probe["PROBE_FAILED"] == "yes", result.stdout + result.stderr
        assert "control state rewrite" in probe["PROBE_MESSAGE"]
        assert str(lanes.state_path) in probe["PROBE_MESSAGE"]
        assert "win32" in probe["PROBE_MESSAGE"]
        assert probe["PROBE_AFTER"] == "ok"
        assert lanes.state()["phase"] == "LANDS-AFTER"
        assert lanes.state()["run_id"] == planted["run_id"]
        assert lanes.staging_litter() == []

    def test_the_refused_rewrite_leaves_the_prior_state_byte_for_byte(self, lanes):
        """The same refusal, asked the narrower question: not "is the file still
        parseable" but "is it still the same file". A rewrite that half-landed
        would pass the case above and fail this one."""
        lanes.write_state()
        before = lanes.state_path.read_bytes()
        result = lanes.drive_controller(
            "\n".join([
                "$state = Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json",
                "$state.phase = 'NEVER-LANDS'",
                "$held = [System.IO.File]::Open($script:StatePath,",
                "    [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read,",
                "    [System.IO.FileShare]::Read)",
                "try { Write-ControlState $state } catch { }",
                "$held.Dispose()",
                "Write-Host 'PROBE_DONE=ok'",
            ])
        )

        assert self._emit(result)["PROBE_DONE"] == "ok"
        assert lanes.state_path.read_bytes() == before
        assert lanes.staging_litter() == []

    def test_contention_that_clears_inside_the_budget_is_absorbed(self, lanes):
        """MUST 1, first half. The budget exists because the interfering handle
        is about to close -- so an operation refused twice with a contention
        code and then free must be run three times and reported as a success,
        not surfaced to the operator as a failed run."""
        lanes.write_state()
        result = lanes.drive_controller(
            "\n".join([
                "$script:tries = 0",
                # 0x80070020 -- ERROR_SHARING_VIOLATION, the code a scanner's
                # handle produces, raised here rather than waited for so the
                # case proves the budget instead of racing it.
                "Invoke-ContendedFileOperation 'probe' {",
                "    $script:tries++",
                "    if ($script:tries -lt 3) {",
                "        throw [System.IO.IOException]::new('held', -2147024864)",
                "    }",
                "}",
                "Write-Host \"PROBE_TRIES=$($script:tries)\"",
            ])
        )

        assert self._emit(result)["PROBE_TRIES"] == "3", result.stdout + result.stderr

    def test_a_failure_that_is_not_contention_is_never_retried(self, lanes):
        """MUST 1, second half, and the reason this is a budget and not a
        blanket retry. A missing directory, a revoked ACL, a bad path: none of
        them become true by being asked again, and a rewrite that retried them
        would be converting a diagnosable fault into a slow one. Exactly one
        attempt, and the original message survives."""
        lanes.write_state()
        result = lanes.drive_controller(
            "\n".join([
                "$script:tries = 0",
                "$failed = 'no'; $message = ''",
                "try {",
                # 0x80070003 -- ERROR_PATH_NOT_FOUND. A Win32 failure, and not
                # one of the contention codes.
                "    Invoke-ContendedFileOperation 'probe' {",
                "        $script:tries++",
                "        throw [System.IO.IOException]::new('gone for good', -2147024893)",
                "    }",
                "} catch { $failed = 'yes'; $message = $_.Exception.Message }",
                "Write-Host \"PROBE_TRIES=$($script:tries)\"",
                "Write-Host \"PROBE_FAILED=$failed\"",
                "Write-Host \"PROBE_MESSAGE=$message\"",
            ])
        )

        probe = self._emit(result)
        assert probe["PROBE_TRIES"] == "1", result.stdout + result.stderr
        assert probe["PROBE_FAILED"] == "yes"
        assert "gone for good" in probe["PROBE_MESSAGE"]
        assert "attempts" not in probe["PROBE_MESSAGE"]

    def test_the_rewrite_publishes_by_rename_from_a_sibling_staging_file(self, lanes):
        """The atomicity the phase model actually depends on. A reader never
        sees a partial control state because the bytes are complete in a
        separate file before anything publishes them, and publishing is one
        rename within one directory -- never a truncate-in-place and never a
        delete followed by a move. The staging file must therefore be a sibling
        of its destination: File.Move degrades to a non-atomic copy across
        volumes, and a staging path anywhere else would license that."""
        lanes.write_state()
        result = lanes.drive_controller(
            "\n".join([
                "$state = Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json",
                "$seen = ''",
                "$state.phase = 'STAGED'",
                # Fail the publish, and the staging file is what is left behind
                # mid-rewrite -- which is how the case can name it at all.
                "$held = [System.IO.File]::Open($script:StatePath,",
                "    [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read,",
                "    [System.IO.FileShare]::Read)",
                "try { Write-ControlState $state } catch { }",
                "$held.Dispose()",
                "$expected = $script:StatePath + '.' + $PID + '.tmp'",
                "$seen = [System.IO.Path]::GetDirectoryName($expected)",
                "Write-Host \"PROBE_STAGING_DIR=$seen\"",
                "Write-Host \"PROBE_STATE_DIR=$([System.IO.Path]::GetDirectoryName($script:StatePath))\"",
            ])
        )

        probe = self._emit(result)
        assert probe["PROBE_STAGING_DIR"] == probe["PROBE_STATE_DIR"]
        assert lanes.staging_litter() == []


class TestT3PlanErrorBoundary:
    """MUST 4. `Invoke-T3Plan` read the plan and recorded the run inside one try
    block, so the first real control-state failure in the field was reported as
    `created T3 plan is unreadable` -- a diagnosis naming the wrong file, the
    wrong process and the wrong remedy, which is how the first of the two failed
    runs was misread. The two failures are unrelated and now say so."""

    _SIBLINGS = ("dev-lanes.core.ps1", "dev-lanes.integrate.ps1")

    def _harness(self, lanes, plan_text):
        plan = lanes.repo.parent / "boundary-plan.json"
        plan.write_text(plan_text, encoding="utf-8")
        return "\n".join([
            "$script:PlanPath = '%s'" % plan.as_posix(),
            # The child that writes the plan is not what either case is about,
            # and it is the only piece stubbed: the plan file it would have
            # produced is planted above, and everything downstream of it --
            # the parse, the payload, the rewrite -- is the shipped code.
            "function Invoke-CanonicalPython {",
            "    param([string[]]$Arguments, [switch]$Quiet)",
            "    return [pscustomobject]@{ Code = 0; Lines = @() }",
            "}",
            "$state = Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json",
        ])

    def test_a_control_state_failure_is_not_reported_as_an_unreadable_plan(self, lanes):
        """The regression proper. The plan is perfectly readable; the control
        state is the thing that cannot be written."""
        lanes.write_state(phase="INTEGRATING")
        body = self._harness(lanes, '{"plan_digest":"sha256:aa","catalog_digest":"sha256:bb","batches":[]}')
        result = lanes.drive_controller(
            body + "\n" + "\n".join([
                "$held = [System.IO.File]::Open($script:StatePath,",
                "    [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read,",
                "    [System.IO.FileShare]::Read)",
                "$ok = Invoke-T3Plan $state",
                "$held.Dispose()",
                "Write-Host \"PROBE_OK=$ok\"",
            ]),
            siblings=self._SIBLINGS,
        )

        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "PROBE_OK=False" in result.stdout
        assert "could not record it" in result.stdout, result.stdout + result.stderr
        assert "T3 plan is unreadable" not in result.stdout, result.stdout
        # The run is still the one that was there: a persistence failure that
        # rewrote nothing must not have rewritten anything.
        assert lanes.state()["phase"] == "INTEGRATING"
        assert lanes.staging_litter() == []

    def test_an_unreadable_plan_is_still_reported_as_an_unreadable_plan(self, lanes):
        """The other side of the same boundary -- separating the two failures is
        only worth anything if the original one still lands where it did."""
        lanes.write_state(phase="INTEGRATING")
        body = self._harness(lanes, "{ this is not json")
        result = lanes.drive_controller(
            body + "\n" + "\n".join([
                "$ok = Invoke-T3Plan $state",
                "Write-Host \"PROBE_OK=$ok\"",
            ]),
            siblings=self._SIBLINGS,
        )

        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "PROBE_OK=False" in result.stdout
        assert "created T3 plan is unreadable" in result.stdout, result.stdout
        assert "could not record it" not in result.stdout


    @pytest.mark.parametrize("code", [0, 7])
    @pytest.mark.parametrize("quiet", [False, True])
    def test_live_forwarding_preserves_output_exit_and_environment(self, tmp_path, code, quiet):
        import json
        import queue
        import threading

        acknowledgement = tmp_path / "ack"
        finished = tmp_path / "finished"
        child = tmp_path / "child.py"
        child.write_text(
            "import os,sys,time\nfrom pathlib import Path\n"
            f"ack=Path({str(acknowledgement)!r})\n"
            "print('child-stdout',flush=True)\n"
            "print('live-progress',file=sys.stderr,flush=True)\n"
            f"deadline=time.monotonic()+15\nwait={not quiet!r}\n"
            "while wait and not ack.exists() and time.monotonic()<deadline: time.sleep(.02)\n"
            f"Path({str(finished)!r}).write_text('done')\n"
            "print('ack='+str(ack.exists()),flush=True)\n"
            f"sys.exit({code})\n", encoding="utf-8",
        )
        core = _TOOL.with_name("dev-lanes.core.ps1")
        def quote(value):
            return "'" + str(value).replace("'", "''") + "'"
        driver = tmp_path / "forward.ps1"
        driver.write_text(
            f". {quote(core)}\n"
            f"$script:Root={quote(tmp_path)}\n"
            f"function Resolve-CanonicalPython {{ {quote(sys.executable)} }}\n"
            "$env:PYTHONPATH='before-forwarding'\n"
            "$ErrorActionPreference='Stop'\n"
            f"$r=Invoke-CanonicalPython @({quote(child)}) {'-Quiet' if quiet else ''}\n"
            "[pscustomobject]@{Code=$r.Code;Lines=@($r.Lines | ForEach-Object {[string]$_});"
            "Path=$env:PYTHONPATH;Preference=[string]$ErrorActionPreference} | ConvertTo-Json -Compress\n",
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [_PWSH.path, "-NoProfile", "-File", str(driver)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        lines = queue.Queue()
        reader = threading.Thread(target=lambda: [lines.put(line) for line in proc.stdout], daemon=True)
        reader.start()
        captured = []
        try:
            if not quiet:
                while True:
                    line = lines.get(timeout=20)
                    captured.append(line)
                    if line.strip() == "live-progress":
                        # The child cannot complete until this observer acknowledges.
                        assert not finished.exists(), captured
                        assert proc.poll() is None
                        acknowledgement.write_text("observed", encoding="utf-8")
                        break
            proc.wait(timeout=25)
        finally:
            acknowledgement.touch()
            if proc.poll() is None:
                proc.wait(timeout=20)
            reader.join(timeout=5)
            proc.stdout.close()
        while not lines.empty():
            captured.append(lines.get_nowait())
        assert proc.returncode == 0, captured
        result = json.loads(captured[-1])
        assert result["Code"] == code
        assert sorted(result["Lines"]) == sorted(["child-stdout", "live-progress", f"ack={not quiet}"])
        assert result["Path"] == "before-forwarding"
        assert result["Preference"] == "Stop"
        if quiet:
            assert len(captured) == 1, captured
        else:
            assert sum(line.strip() == "live-progress" for line in captured) == 1


class TestMergeFailure:
    """The conflict path is unreachable behind D14, but
    the restore machinery it guarded is not dead: every non-conflict merge
    failure lands on it too. This case reaches it through an injected merge
    failure and holds it to the D16 abort contract.

    Content conflicts themselves are drilled where D20 says they belong -- lane
    sync -- in Gepetto/E3/tests/test_assign_sync_drills.py."""

    def test_merge_failure_auto_aborts_and_closes_the_run(self, linked_lanes):
        linked_lanes.install_merge_blocker_hook()
        r = linked_lanes.run("prepare")
        assert r.returncode == EXIT_CONFLICT, r.stdout + r.stderr
        assert "merge %s failed" % linked_lanes.branch in r.stdout
        # D8: the operator sees WHICH check caught them, not a generic verdict.
        assert "untracked working tree files would be overwritten" in r.stdout
        # D16 step 1, tolerated: git never recorded MERGE_HEAD for a merge it
        # refused, so there is nothing to abort -- and that is not a failure.
        assert "no merge in progress" in r.stdout
        assert "worktree clean" in r.stdout
        assert linked_lanes.phase() == "IDLE"
        assert not linked_lanes.state_path.exists()
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        archived = list(linked_lanes.archived_states().values())
        assert [state["phase"] for state in archived] == ["ABORTED"]

class TestIllegalPhase:
    def test_release_without_verify(self, lanes):
        lanes.run("prepare")
        r = lanes.run("release")
        assert r.returncode == EXIT_ILLEGAL
        assert lanes.phase() == "INTEGRATING"

    def test_abort_without_a_lock(self, lanes):
        r = lanes.run("abort")
        assert r.returncode == EXIT_ILLEGAL

    def test_release_without_the_operator_commit_is_blocked(self, lanes):
        lanes.run("prepare")
        lanes.run("verify")
        r = lanes.run("release")
        assert r.returncode == EXIT_BLOCKED
        assert "not a merge commit" in r.stdout
        assert lanes.phase() == "VERIFIED"

class TestAbort:
    def test_abort_from_integrating_restores_the_branch(self, lanes):
        lanes.run("prepare")
        r = lanes.run("abort")
        assert r.returncode == EXIT_OK
        assert lanes.phase() == "IDLE"
        assert lanes.current_branch() == lanes.branch

    def test_abort_from_verified_also_works(self, lanes):
        lanes.run("prepare")
        lanes.run("verify")
        assert lanes.run("abort").returncode == EXIT_OK
        assert lanes.phase() == "IDLE"
        # F168-19: before the merge commit, abort keeps its D16 contract.
        assert lanes.current_branch() == lanes.branch
        archived = list(lanes.archived_states().values())
        assert [state["phase"] for state in archived] == ["ABORTED"]

    @staticmethod
    def _untouched(lanes):
        """Everything a refused abort must leave exactly as it found it."""
        return (
            lanes.state_path.read_bytes(),
            lanes.run_git("for-each-ref", "--format=%(refname) %(objectname)").stdout,
            lanes.run_git("rev-parse", "HEAD").stdout,
            lanes.current_branch(),
            lanes.run_git("status", "--porcelain=v1", "-uall").stdout,
            (lanes.common_dir / "MERGE_HEAD").is_file(),
            lanes.archived_states(),
        )

    def _assert_refused(self, lanes, before, ref):
        aborted = lanes.run("abort")
        assert aborted.returncode == EXIT_BLOCKED, aborted.stdout + aborted.stderr
        assert _result_block(aborted)["RESULT"] == "BLOCKED"
        assert "contains the verified candidate" in aborted.stdout
        assert "(F168-19)" not in aborted.stdout
        assert f"{ref} at " in aborted.stdout
        assert f"release -Branch {lanes.branch}" in aborted.stdout
        assert "run closed" not in aborted.stdout
        assert self._untouched(lanes) == before
        assert lanes.phase() == "VERIFIED"

    def test_abort_after_the_merge_commit_is_refused(self, lanes):
        """F168-19: the merge commit exists, so the run has published -- abort
        would archive it ABORTED while the merge stays on master."""
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        before = self._untouched(lanes)

        self._assert_refused(lanes, before, "refs/heads/master")

        released = lanes.run("release")
        assert released.returncode == EXIT_OK, released.stdout + released.stderr
        archived = list(lanes.archived_states().values())
        assert [state["phase"] for state in archived] == ["RELEASED"]

    def test_abort_is_refused_when_the_remote_already_contains_the_candidate(
        self, lanes
    ):
        """The remote-tracking ref counts too, as last fetched -- abort itself
        never fetches."""
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        side = lanes.repo.parent / "side-merge"
        _git(".", "clone", str(lanes.origin), str(side))
        _git(side, "config", "user.email", "side@example.invalid")
        _git(side, "config", "user.name", "Side Lane")
        _git(side, "merge", "--no-ff", "-m", "published elsewhere", f"origin/{lanes.branch}")
        _git(side, "push", "origin", "master")
        assert lanes.run_git("fetch", "origin").returncode == EXIT_OK
        before = self._untouched(lanes)

        self._assert_refused(lanes, before, "refs/remotes/origin/master")

class TestLinkedWorktreeReturnBranch:
    def test_prepare_integrates_foreign_target_and_abort_restores_return_branch(
        self, linked_lanes
    ):
        prepared = linked_lanes.run("prepare")
        assert prepared.returncode == EXIT_OK, prepared.stdout + prepared.stderr
        payload = linked_lanes.payload()
        assert payload["branch"] == linked_lanes.branch
        assert payload["return_branch"] == linked_lanes.return_branch
        assert linked_lanes.current_branch() == "master"
        assert (
            _git(
                linked_lanes.target_worktree,
                "rev-parse", "--abbrev-ref", "HEAD",
            ).stdout.strip()
            == linked_lanes.branch
        )

        aborted = linked_lanes.run("abort")
        assert aborted.returncode == EXIT_OK, aborted.stdout + aborted.stderr
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.phase() == "IDLE"

    def test_merge_failure_restores_return_branch_not_foreign_target(
        self, linked_lanes
    ):
        before = linked_lanes.sha(linked_lanes.return_branch)
        linked_lanes.install_merge_blocker_hook()
        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_CONFLICT, result.stdout + result.stderr
        assert "restoring return branch" in result.stdout
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.sha(linked_lanes.return_branch) == before
        assert linked_lanes.phase() == "IDLE"

    def test_failed_explicit_abort_return_preserves_lock(self, linked_lanes):
        assert linked_lanes.run("prepare").returncode == EXIT_OK
        before = linked_lanes.state()
        linked_lanes.add_return_branch_blocker("abort-return-blocker")

        aborted = linked_lanes.run("abort")
        assert aborted.returncode == EXIT_BLOCKED
        assert "could not restore return branch" in aborted.stdout
        assert "Control state retained for recovery" in aborted.stdout
        assert "run closed" not in aborted.stdout
        assert not linked_lanes.archived_states()
        assert linked_lanes.state() == before
        assert linked_lanes.phase() == "INTEGRATING"
        assert linked_lanes.current_branch() == "master"

    def test_failed_t3_plan_recovery_preserves_created_lock(self, linked_lanes):
        plan_path, _ = linked_lanes.evidence_paths()
        result = linked_lanes.raw_run(
            "prepare",
            "-Branch", linked_lanes.branch,
            "-CanonicalPython", str(linked_lanes.failing_plan_python()),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert result.returncode == EXIT_BLOCKED, result.stdout + result.stderr
        assert "candidate-bound T3 plan creation failed" in result.stdout
        assert "could not restore return branch" in result.stdout
        assert "Control state retained for recovery" in result.stdout
        assert "run closed" not in result.stdout
        state = linked_lanes.state()
        assert state is not None
        assert state["phase"] == "INTEGRATING"
        assert state["integrate"]["return_branch"] == linked_lanes.return_branch
        assert linked_lanes.current_branch() == "master"

    def test_merge_failure_with_a_blocked_return_preserves_the_run(
        self, linked_lanes
    ):
        """The case the legacy lock could not represent at all.

        The merge failed AND the return branch could not be restored, so the lane
        is stranded on master. The tool used to hold no record at this point and
        reported "Recovery is incomplete; no durable integration lock was
        created" -- an unrecoverable state with no record of it. Acquisition now
        precedes the first mutation, so the run survives to be recovered.
        """
        linked_lanes.install_merge_blocker_hook(also_block_return=True)
        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_BLOCKED, result.stdout + result.stderr
        assert "could not restore return branch" in result.stdout
        assert "Control state retained for recovery" in result.stdout
        assert "run closed" not in result.stdout
        state = linked_lanes.state()
        assert state is not None
        assert state["phase"] == "INTEGRATING"
        assert state["integrate"]["return_branch"] == linked_lanes.return_branch
        assert state["state_hashes"]["return_tip"] == linked_lanes.sha(
            linked_lanes.return_branch
        )
        assert not linked_lanes.archived_states()
        assert linked_lanes.current_branch() == "master"

    def test_release_prints_return_branch_not_foreign_target(self, linked_lanes):
        assert linked_lanes.run("prepare").returncode == EXIT_OK
        assert linked_lanes.run("verify").returncode == EXIT_OK
        _git(linked_lanes.repo, "commit", "--no-edit")
        released = linked_lanes.run("release")
        assert released.returncode == EXIT_OK, released.stdout + released.stderr
        # BL-147 AP-5d (PL R4): release RETURNS to the recorded return branch
        # itself - never to the foreign target, and never leaving master checked
        # out for an operator step to undo.
        assert f"switch {linked_lanes.return_branch} (the recorded return branch)" in released.stdout
        assert f"RETURN_POSITION: on '{linked_lanes.return_branch}'" in released.stdout
        assert f"switch {linked_lanes.branch}" not in released.stdout
        assert linked_lanes.current_branch() == linked_lanes.return_branch
        assert linked_lanes.phase() == "IDLE"

    def test_prepare_from_master_fails_closed(self, linked_lanes):
        _git(linked_lanes.repo, "switch", "master")
        result = linked_lanes.run("prepare")
        assert result.returncode == EXIT_BLOCKED
        assert "already checked out in the integration worktree" in result.stdout
        assert linked_lanes.current_branch() == "master"
        assert linked_lanes.phase() == "IDLE"

class TestMasterCommitGuard:
    @pytest.mark.parametrize("extra", [(), ("--no-verify",)])
    def test_direct_master_message_commit_blocks(self, lanes, extra):
        _git(lanes.repo, "switch", "master")
        lanes.write("direct.txt", "blocked\n")
        _git(lanes.repo, "add", "direct.txt")
        result = lanes.run_git("commit", *extra, "-m", "direct master")
        assert result.returncode != EXIT_OK
        assert "BLOCK: direct master commit" in result.stderr
        assert lanes.sha("HEAD") == lanes.sha("origin/master")

    def test_verified_merge_no_edit_passes(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        committed = lanes.run_git("commit", "--no-edit")
        assert committed.returncode == EXIT_OK, committed.stdout + committed.stderr
        assert len(_git(lanes.repo, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()) == 3

    def test_verified_merge_ignores_poisoned_ambient_python(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        env, marker = lanes.poisoned_ambient_python()
        committed = lanes.run_git("commit", "--no-edit", env=env)
        assert committed.returncode == EXIT_OK, committed.stdout + committed.stderr
        assert not marker.exists(), "hook must not invoke ambient python"

    @pytest.mark.parametrize("canonical_state", ["missing", "unusable"])
    def test_canonical_interpreter_failure_blocks_merge_commit(
        self, lanes, canonical_state
    ):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        lanes.disable_canonical_python(canonical_state)
        result = lanes.run_git("commit", "--no-edit")
        assert result.returncode != EXIT_OK
        assert f"canonical repository interpreter {canonical_state}" in result.stderr

    @pytest.mark.parametrize("lock_state", ["missing", "corrupt", "schema"])
    def test_invalid_lock_blocks_prepared_merge_commit(self, lanes, lock_state):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        if lock_state == "missing":
            lanes.state_path.unlink()
        elif lock_state == "corrupt":
            lanes.state_path.write_text("{broken", encoding="ascii")
        else:
            lanes.write_state(schema_version=2)
        result = lanes.run_git("commit", "--no-edit")
        assert result.returncode != EXIT_OK
        assert "BLOCK:" in result.stderr

    def test_non_master_commit_is_unaffected(self, lanes):
        lanes.disable_canonical_python("missing")
        env, marker = lanes.poisoned_ambient_python()
        env["GEPETTO_MASTER_GUARD"] = "break-glass"
        lanes.write("ordinary.txt", "ordinary\n")
        _git(lanes.repo, "add", "ordinary.txt")
        committed = lanes.run_git("commit", "-m", "ordinary lane commit", env=env)
        assert committed.returncode == EXIT_OK, committed.stdout + committed.stderr
        pushed = lanes.run_git("push", env=env)
        assert pushed.returncode == EXIT_OK, pushed.stdout + pushed.stderr
        assert not marker.exists(), "non-master hooks must not require Python"
        assert not lanes.audit_path.exists(), "non-master operations are not bypasses"

    def test_break_glass_requires_reason_and_writes_audit(self, lanes):
        _git(lanes.repo, "switch", "master")
        lanes.write("emergency.txt", "emergency\n")
        _git(lanes.repo, "add", "emergency.txt")
        refused = lanes.run_git(
            "commit", "-m", "emergency", env={"GEPETTO_MASTER_GUARD": "break-glass"}
        )
        assert refused.returncode != EXIT_OK
        assert "requires GEPETTO_MASTER_GUARD_REASON" in refused.stderr
        allowed = lanes.run_git(
            "commit", "-m", "emergency", env={
                "GEPETTO_MASTER_GUARD": "break-glass",
                "GEPETTO_MASTER_GUARD_REASON": "incident-126",
            },
        )
        assert allowed.returncode == EXIT_OK, allowed.stdout + allowed.stderr
        assert "BREAK-GLASS ACTIVE" in allowed.stderr
        audit = lanes.audit_path.read_text(encoding="utf-8")
        assert "hook=prepare-commit-msg" in audit
        assert "reason=incident-126" in audit

class TestMasterPushGuard:
    def test_valid_verified_merge_only_range_passes(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode == EXIT_OK, pushed.stdout + pushed.stderr

    def test_verified_push_ignores_poisoned_ambient_python(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        env, marker = lanes.poisoned_ambient_python()
        pushed = lanes.run_git("push", "origin", "master", env=env)
        assert pushed.returncode == EXIT_OK, pushed.stdout + pushed.stderr
        assert not marker.exists(), "hook must not invoke ambient python"

    @pytest.mark.parametrize("canonical_state", ["missing", "unusable"])
    def test_canonical_interpreter_failure_blocks_master_push(
        self, lanes, canonical_state
    ):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        lanes.disable_canonical_python(canonical_state)
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode != EXIT_OK
        assert f"canonical repository interpreter {canonical_state}" in pushed.stderr

    def test_first_parent_direct_commit_in_range_blocks(self, lanes):
        _git(lanes.repo, "switch", "master")
        lanes.write("direct.txt", "direct\n")
        _git(lanes.repo, "add", "direct.txt")
        bypass = {
            "GEPETTO_MASTER_GUARD": "break-glass",
            "GEPETTO_MASTER_GUARD_REASON": "construct disposable negative range",
        }
        assert lanes.run_git("commit", "-m", "direct", env=bypass).returncode == EXIT_OK
        tested = lanes.sha("HEAD")
        _git(lanes.repo, "merge", "--no-ff", "--no-commit", lanes.branch)
        lanes.write_state(hash_overrides={"head": tested})
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode != EXIT_OK
        assert "first-parent non-merge commit" in pushed.stderr

    @pytest.mark.parametrize("lock_state", ["missing", "corrupt", "schema"])
    def test_invalid_lock_blocks_master_push(self, lanes, lock_state):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        if lock_state == "missing":
            lanes.state_path.unlink()
        elif lock_state == "corrupt":
            lanes.state_path.write_text("{broken", encoding="ascii")
        else:
            lanes.write_state(schema_version=99)
        pushed = lanes.run_git("push", "origin", "master")
        assert pushed.returncode != EXIT_OK
        assert "BLOCK:" in pushed.stderr

    def test_break_glass_push_requires_reason_and_audits(self, lanes):
        assert lanes.run("prepare").returncode == EXIT_OK
        assert lanes.run("verify").returncode == EXIT_OK
        assert lanes.run_git("commit", "--no-edit").returncode == EXIT_OK
        lanes.state_path.write_text("{broken", encoding="ascii")
        refused = lanes.run_git(
            "push", "origin", "master", env={"GEPETTO_MASTER_GUARD": "break-glass"}
        )
        assert refused.returncode != EXIT_OK
        assert "requires GEPETTO_MASTER_GUARD_REASON" in refused.stderr
        allowed = lanes.run_git(
            "push", "origin", "master", env={
                "GEPETTO_MASTER_GUARD": "break-glass",
                "GEPETTO_MASTER_GUARD_REASON": "recover verified release",
            },
        )
        assert allowed.returncode == EXIT_OK, allowed.stdout + allowed.stderr
        assert "BREAK-GLASS ACTIVE" in allowed.stderr
        audit = lanes.audit_path.read_text(encoding="utf-8")
        assert "hook=pre-push" in audit
        assert "reason=recover verified release" in audit

    def test_zero_remote_master_tuple_blocks_and_other_ref_passes(self, lanes):
        shell = _posix_sh(lanes.repo)
        assert shell is not None, "Git POSIX sh is required for hook smoke"
        hook = lanes.repo / ".githooks" / "pre-push"
        local = lanes.sha("HEAD")
        zero = "0" * 40
        blocked = subprocess.run(
            [shell, str(hook)], cwd=lanes.repo, capture_output=True, env=_posix_sh_env(lanes.repo),
            input=f"refs/heads/master {local} refs/heads/master {zero}\n".encode(),
        )
        assert blocked.returncode != EXIT_OK
        assert b"creation/replacement" in blocked.stderr
        allowed = subprocess.run(
            [shell, str(hook)], cwd=lanes.repo, capture_output=True, env=_posix_sh_env(lanes.repo),
            input=f"refs/heads/topic {local} refs/heads/topic {zero}\n".encode(),
        )
        assert allowed.returncode == EXIT_OK, (allowed.stdout + allowed.stderr).decode()
