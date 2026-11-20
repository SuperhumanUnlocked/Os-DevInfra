"""Dependency maintenance guard verdicts; product world parity remains product-owned."""
import pytest
from gepetto_devinfra.devtools.dep_surface import (
 ASSESSMENT_WORLD, CLEAN, DEPENDENCY_CONTRACT_FILES,
 MAINTENANCE_CONTRACT_FILES, UNDECLARED, GitError, changed_files, classify,
 default_ref_range, exempt_contract_files, scan,
)
_MERGE_BASE = "abc1234"

def fake_git(changed, merge_base=_MERGE_BASE, fail_on=()):
    """Git runner returning canned output; records every invocation."""
    calls = []

    def _run(args):
        calls.append(list(args))
        if args[0] in fail_on:
            raise GitError(f"git {args[0]} failed (fake)")
        if args[0] == "merge-base":
            return merge_base + "\n"
        if args[0] == "diff":
            return "\n".join(changed) + ("\n" if changed else "")
        raise AssertionError(f"unexpected git call: {args}")

    _run.calls = calls
    return _run


class TestClassify:
    def test_no_changes_is_clean(self):
        assert classify([]) == (CLEAN, ())

    def test_ordinary_code_change_is_clean(self):
        verdict, hits = classify(["Gepetto/M2/service.py", "Gepetto/EC/router/config/router.yaml"])
        assert (verdict, hits) == (CLEAN, ())

    @pytest.mark.parametrize("path", sorted(MAINTENANCE_CONTRACT_FILES))
    def test_every_guarded_contract_file_trips_the_verdict(self, path):
        """All six files of the guarded worlds are verdicts on their own."""
        verdict, hits = classify(["Gepetto/M2/service.py", path])
        assert verdict == UNDECLARED
        assert hits == (path,)

    def test_pyproject_alone_trips_without_uv_lock(self):
        """Indirect regeneration rule: 'touches uv.lock' is NOT the criterion."""
        assert classify(["pyproject.toml"])[0] == UNDECLARED

    def test_python_version_alone_trips_without_uv_lock(self):
        assert classify([".python-version"])[0] == UNDECLARED

    def test_device_agent_world_counts_too(self):
        assert classify(["Gepetto/EC/device_agents/uv.lock"])[0] == UNDECLARED

    @pytest.mark.parametrize("path", [
        "rust-toolchain.toml",
        "Gepetto/Epoptis/observer/rust-toolchain.toml",
        "future/nested/rust-toolchain.toml",
        "tools/rust/seed/Cargo.toml",
        "tools/rust/seed/future/nested/file.rs",
        "tools/rust/tool-pins.toml",
        "tools/Invoke-RustProvision.ps1",
    ])
    def test_rust_provisioning_requires_maintenance(self, path):
        assert classify([path]) == (UNDECLARED, (path,))

    def test_assessment_world_is_tracked_but_not_a_verdict(self):
        """BL-147 AP-X WO-X-B (PL R1): the Assessment world is exempt from the
        Maintenance requirement; its files are still reported as touched."""
        for path in ASSESSMENT_WORLD:
            assert path in DEPENDENCY_CONTRACT_FILES
            assert classify([path]) == (CLEAN, ())
            assert exempt_contract_files(["Gepetto/M2/service.py", path]) == (path,)

    def test_an_exempt_file_does_not_hide_a_guarded_one(self):
        paths = ["Gepetto/E3/assessment/uv.lock", "uv.lock"]
        assert classify(paths) == (UNDECLARED, ("uv.lock",))
        assert exempt_contract_files(paths) == ("Gepetto/E3/assessment/uv.lock",)

    @pytest.mark.parametrize("path", [
        "Gepetto/E3/devtools/pyproject.toml.template",
        "docs/uv.lock.md",
        "Spike/pyproject.toml",
        "Gepetto/Epoptis/observer/Cargo.toml",
        "Gepetto/Epoptis/observer/Cargo.lock",
        "Gepetto/Epoptis/observer/src/main.rs",
        "tools/rust/seedling/src/lib.rs",
        "tools/rust/seed",
        "tools/rust/tool-pins.toml.bak",
        "tools/Invoke-RustProvision.ps1.template",
        "nested/rust-toolchain.toml.bak",
        "nested/rust-toolchain.toml/other.toml",
    ])
    def test_similarly_named_files_do_not_trip(self, path):
        assert classify([path]) == (CLEAN, ())

    @pytest.mark.parametrize("paths,hits", [
        (["uv.lock", "Gepetto/M2/service.py", "pyproject.toml"], ("uv.lock", "pyproject.toml")),
        (["uv.lock", "tools/rust/seed/rust-toolchain.toml", "Gepetto/M2/service.py",
          "pyproject.toml", "rust-toolchain.toml"],
         ("uv.lock", "tools/rust/seed/rust-toolchain.toml", "pyproject.toml", "rust-toolchain.toml")),
    ])
    def test_multiple_hits_preserve_input_order(self, paths, hits):
        assert classify(paths)[1] == hits


class TestScan:
    def test_clean_branch(self):
        result = scan(fake_git(["Gepetto/M2/service.py"]))
        assert result.verdict == CLEAN
        assert result.is_clean
        assert result.files == ()

    def test_undeclared_branch(self):
        result = scan(fake_git(["uv.lock", "Gepetto/M2/service.py"]))
        assert result.verdict == UNDECLARED
        assert not result.is_clean
        assert result.files == ("uv.lock",)

    def test_default_range_is_merge_base_to_head(self):
        runner = fake_git([])
        assert default_ref_range(runner) == f"{_MERGE_BASE}..HEAD"
        assert runner.calls[0] == ["merge-base", "master", "HEAD"]

    def test_scan_uses_default_range_when_none_given(self):
        runner = fake_git([])
        assert scan(runner).ref_range == f"{_MERGE_BASE}..HEAD"

    def test_explicit_range_skips_merge_base(self):
        runner = fake_git([])
        result = scan(runner, ref_range="v1..v2")
        assert result.ref_range == "v1..v2"
        assert not any(c[0] == "merge-base" for c in runner.calls)

    def test_custom_base_ref_is_forwarded(self):
        runner = fake_git([])
        scan(runner, base_ref="origin/master")
        assert runner.calls[0] == ["merge-base", "origin/master", "HEAD"]

    def test_git_failure_propagates(self):
        with pytest.raises(GitError):
            scan(fake_git([], fail_on=("merge-base",)))

    def test_scan_issues_only_read_only_git_commands(self):
        runner = fake_git(["uv.lock"])
        scan(runner)
        assert {c[0] for c in runner.calls} <= {"merge-base", "diff"}


class TestChangedFiles:
    def test_blank_lines_are_dropped(self):
        assert changed_files(fake_git(["a.py", "", "  ", "b.py"]), "r") == ("a.py", "b.py")

    def test_empty_diff(self):
        assert changed_files(fake_git([]), "r") == ()


class TestRender:

    def test_exempt_files_are_named_under_a_clean_verdict(self):
        result = scan(fake_git(["Gepetto/E3/assessment/uv.lock"]))
        assert result.verdict == CLEAN and result.is_clean
        out = result.render()
        assert "no Maintenance-requiring dependency-contract file touched" in out
        assert "~ Gepetto/E3/assessment/uv.lock" in out
