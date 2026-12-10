"""Candidate-owned oracles for disposable controller/provider integration proofs."""
from dataclasses import replace
from pathlib import Path
from os_devinfra.quality.catalog import EvidenceCatalog, ProviderContext
from os_devinfra.quality.contracts import (
    EvidenceFamily, EvidenceMember, EvidenceCategory, ObservationScope, EdgeQuality,
    MemberRole, MemberDerivation, PrivilegeLevel,
)
from os_devinfra.quality.repository_policy import RepositorySelector, PRODUCT
from os_devinfra.quality.worlds import WORLD_ROOTS, world_interpreter_identity


def drill_catalog(context):
    def family(name, trigger, provider, selector):
        return EvidenceFamily(1, name, 'The disposable candidate oracle executes with bound member coverage.',
            'fixture', EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED,
            (trigger,), EdgeQuality.DERIVABLE_COMPLETE, None, True, False,
            (EvidenceMember({'pytest_assessment':'pytest-assessment','pytest_elevated':'pytest'}.get(provider,provider)+':'+selector,provider,MemberRole.ORACLE,MemberDerivation.INDEPENDENT,True),))
    families=(
        family('fixture.standard','os_organism/E3/devtools/provenance.py','pytest','os_organism/tests/test_drill_candidate.py'),
        family('fixture.elevated','fixture/elevated.txt','pytest_elevated','os_organism/tests/test_drill_elevated.py'),
        family('world.assessment','fixture/assessment.txt','pytest_assessment',WORLD_ROOTS['assessment']),
    )
    providers=(ProviderContext('pytest',context),ProviderContext('full_pytest',context),
        ProviderContext('pytest_elevated',replace(context,privilege=PrivilegeLevel.ELEVATED)),
        ProviderContext('pytest_assessment',replace(context,interpreter_identity=world_interpreter_identity(context.interpreter_identity,'assessment'))))
    rows=[]
    for f in families:
        rows.extend(RepositorySelector(f.id,'trigger',t,PRODUCT,t) for t in f.triggers)
        rows.extend(RepositorySelector(f.id,'member',m.id,PRODUCT,m.id.partition(':')[2],(m.id.partition(':')[2],)) for m in f.members)
    # The productive v2 constructor validates every world/selector and digest field.
    return EvidenceCatalog(2,families,providers,(),repository_selectors=tuple(rows))


def plant_oracles(root):
    root=Path(root)
    legacy=root/'os_organism/E3/devtools/tests/test_provenance.py'
    if legacy.exists():
        from tests.process_support import TOOL_ROOT
        assert legacy.read_bytes()==(TOOL_ROOT/'tests/devtools/test_provenance.py').read_bytes()
        legacy.unlink()
    (root/'fixture-oracle-input.txt').write_text('candidate evidence',encoding='utf-8')
    source=('from pathlib import Path\n'
            'def test_candidate_input():\n'
            '    assert (Path.cwd()/"fixture-oracle-input.txt").read_text()=="candidate evidence"\n')
    # Assessment executes with the product root as cwd, like the root provider.
    for relative in ('os_organism/tests/test_drill_candidate.py','os_organism/tests/test_drill_elevated.py',WORLD_ROOTS['assessment']+'/test_drill_assessment.py'):
        target=root/relative;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(source,encoding='utf-8')
