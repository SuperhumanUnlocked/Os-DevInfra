"""A test session must not write outside its basetemp.

That invariant was asserted nowhere until BL-138, and BL-133 AP-X-3 found what
the silence cost: five M2 modules patched `service._get_result_store` from a
*fixture*, so every sibling case in the same module wrote the operator's live
`access.db` (8 rows -> 4 in one `pytest Gepetto/M2` run).

Until BL-147 AP-3 this file proved it by re-running the whole non-process
`Gepetto` scope in a child and hashing the live state around it -- a replica of
the Full-pytest batch that cost ~280 s and never saw a `process`, elevated or
Assessment-world session. The observation now lives where the sessions are:
`execution.execute_plan_batch` brackets EVERY batch it executes with a snapshot
of the declared state roots (`Gepetto/**/data`, logical DB content; the three
`%TEMP%` roots, by entry) and BLOCKS the batch on any difference
(`execution.StateBracket`). The snapshot mechanics are proved in
`Gepetto/E3/quality/tests/test_state_bracket.py`.

What remains here is the Family's evidence that the bracket really decides a
batch: one oracle that a planted write in a declared root BLOCKS it, and one that
a clean batch still PASSES -- a bracket that refused everything would satisfy the
first alone. Both drive the real `execute_plan_batch` with a fake provider, over
declared roots that live under this test's own `tmp_path`, so proving the
refusal never writes the state it protects.
"""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

import tempfile
from pathlib import Path
from types import SimpleNamespace

from gepetto_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    MemberDerivation,
    MemberRole,
    ObservationScope,
    PrivilegeLevel,
    ProviderOutcome,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
)
from gepetto_devinfra.quality.catalog import (
    FULL_PYTEST_PROVIDER,
    PYTEST_PROVIDER,
    OwnerBoundary,
    ProviderContext,
)
from gepetto_devinfra.quality.execution import STATE_TEMP_ROOTS, execute_plan_batch
from gepetto_devinfra.quality.member_coverage import write_covering_trace_from_argv

import pytest


@pytest.fixture(autouse=True)
def synthetic_bracket_identity(monkeypatch):
    # This in-process fake-provider oracle measures writes, not executable origin.
    from gepetto_devinfra.quality import contracts, execution
    identity = lambda product_root=None: ('1' * 40, 'sha256:' + '2' * 64)
    monkeypatch.setattr(contracts, 'executed_tool_identity', identity)
    monkeypatch.setattr(execution, 'executed_tool_identity', identity)


MEMBER = "pytest:Gepetto/E3/tests/test_write_boundary.py::TestTheBracketBlocksAWrite"


def _context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1",
        worktree_identity="wt",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX1",
        serialized=False,
    )


def _catalog() -> EvidenceCatalog:
    family = EvidenceFamily(
        schema_version=1,
        id="test.bracket",
        property="A synthetic Family whose batch the bracket observes.",
        owner="E3",
        evidence_category=EvidenceCategory.DEVINFRA,
        observation_scope=ObservationScope.BOUNDED,
        triggers=("bracket.py",),
        edge_quality=EdgeQuality.EXPLICIT,
        fallback="GLOBAL",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(EvidenceMember(
            MEMBER, PYTEST_PROVIDER, MemberRole.ORACLE, MemberDerivation.INDEPENDENT,
        ),),
    )
    return fixture_catalog(
        1,
        (family,),
        (
            ProviderContext(PYTEST_PROVIDER, _context()),
            ProviderContext(FULL_PYTEST_PROVIDER, _context()),
        ),
        (OwnerBoundary("E3", ("owned/",), ("test.bracket",), (), False),),
    )


def _run(tmp_path: Path, write) -> object:
    """One real bracketed batch; `write(lane_root, temp_base)` is the provider."""
    catalog = _catalog()
    changeset = ChangeSet.create(
        base_identity="base:bracket",
        head_identity="head:bracket",
        entries=(SnapshotEntry(
            "bracket.py", SnapshotArea.WORKTREE, ChangeKind.MODIFIED,
            digest_content(b"bracket.py"), "100644",
        ),),
        catalog_digest=catalog.digest,
    )
    plan = plan_development(changeset, catalog)
    batch = plan.batches[0]
    lane_root = tmp_path / "lane"
    data = lane_root / "Gepetto" / "capability" / "data"
    data.mkdir(parents=True)
    (data / "live.txt").write_text("live state", encoding="utf-8")
    temp_base = Path(tempfile.gettempdir())
    for name in STATE_TEMP_ROOTS:
        (temp_base / name).mkdir(parents=True, exist_ok=True)

    def provider(argv, cwd):
        write_covering_trace_from_argv(argv, batch)
        write(lane_root, temp_base, tmp_path / "basetemp")
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    return execute_plan_batch(
        plan=plan,
        catalog=catalog,
        invocation_gate=plan.requested_gate,
        batch_id=batch.id,
        actual_context=batch.required_context,
        lane_root=lane_root,
        canonical_python=Path(r"D:\Gepetto_Os\.venv\Scripts\python.exe"),
        powershell_path=Path("pwsh.exe"),
        source_probe=lambda: plan.source_identity,
        runner=provider,
        pytest_basetemp=tmp_path / "basetemp",
        timing=False,
        state_temp_base=temp_base,
    )


class TestTheBracketBlocksAWrite:
    """ORACLE: a batch that writes a declared state root is refused, and the
    receipt names exactly what moved."""

    def test_a_planted_temp_root_write_blocks_the_batch(self, tmp_path):
        def leak(lane_root, temp_base, basetemp):
            (temp_base / "gepetto-t3" / "leaked-by-a-test").mkdir()

        receipt = _run(tmp_path, leak)
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert receipt.state_drift == ("created:   %TEMP%/gepetto-t3/leaked-by-a-test",)
        assert "state bracket" in receipt.provider_result.detail
        assert all(a.outcome is ProviderOutcome.EXECUTION_ERROR for a in receipt.attestations)

    def test_a_planted_data_dir_write_blocks_the_batch(self, tmp_path):
        def leak(lane_root, temp_base, basetemp):
            data = lane_root / "Gepetto" / "capability" / "data"
            (data / "live.txt").write_text("rewritten by a test", encoding="utf-8")
            (data / "new.txt").write_text("x", encoding="utf-8")

        receipt = _run(tmp_path, leak)
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert receipt.state_drift == (
            "created:   Gepetto/capability/data/new.txt",
            "rewritten: Gepetto/capability/data/live.txt",
        )


class TestACleanBatchPasses:
    """NON_VACUITY: the same bracket passes a batch that writes only its own
    basetemp and its own node trace -- a bracket that blocked everything would
    satisfy the oracle above and decide nothing."""

    def test_basetemp_and_own_trace_writes_pass(self, tmp_path):
        def clean(lane_root, temp_base, basetemp):
            basetemp.mkdir(parents=True, exist_ok=True)
            (basetemp / "scratch.txt").write_text("allowed", encoding="utf-8")

        receipt = _run(tmp_path, clean)
        assert receipt.state_drift == ()
        assert receipt.provider_result.outcome is ProviderOutcome.PASS
