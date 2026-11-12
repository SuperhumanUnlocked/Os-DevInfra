"""Explicit candidate-world models for pre-existing planner mechanics tests."""
from dataclasses import replace as dataclass_replace
from gepetto_devinfra.quality.catalog import EvidenceCatalog
from gepetto_devinfra.quality.identity import ContractError
from gepetto_devinfra.quality.repository_policy import RepositorySelector, PRODUCT, maintained_declarations


def _resolved_projections():
    """(family, member id) -> RepositorySelector of every DYNAMIC member the fixture candidate resolves.

    A DYNAMIC member's id is a physical prefix (plus `#<slot>`), not its selector, so a
    catalog rebuilt from Families must keep the resolver's projection (BL-182 WO-4-C).
    """
    from tests.catalog_support import fixture_projections
    return fixture_projections()


def declarations(families):
    out=[]
    known=_resolved_projections()
    for family in families:
        resolved={(family.id,m.id):known[(family.id,m.id)] for m in family.members if (family.id,m.id) in known}
        try: out.extend(maintained_declarations((family,),resolved))
        except ContractError as error:
            if 'FAMILY_AUDIENCE_UNDECLARED' not in str(error): raise
            out.extend(RepositorySelector(family.id,'trigger',t,PRODUCT,t) for t in family.triggers)
            out.extend(RepositorySelector(family.id,'member',m.id,PRODUCT,m.id.partition(':')[2],(m.id.partition(':')[2],)) for m in family.members)
    return tuple(out)


def fixture_catalog(*args,**kwargs):
    values=list(args)
    if values: values[0]=2
    else: kwargs['schema_version']=2
    families=kwargs.get('families',values[1] if len(values)>1 else ())
    kwargs.setdefault('repository_selectors',declarations(families))
    return EvidenceCatalog(*values,**kwargs)


def with_projected_hook_drills(catalog):
    """The catalog with `dev.master_guard_hooks` projected into product plans
    again, exactly as before BL-163 AP-4 (F163-08).

    It was the one DEVINFRA-category, BOUNDED, `process`-marked Family a product
    plan carried, so it is what the T3 omission (`DEVINFRA_ONLY_OMITTED`) and the
    D26 marker exemption were exercised on. The live catalog no longer has such a
    Family; the mechanisms are still engine code and keep this real-shaped case.
    """
    selectors=tuple(dataclass_replace(item,product_selectors=(item.physical,))
        if item.family_id=='dev.master_guard_hooks' and item.kind=='member' else item
        for item in catalog.repository_selectors)
    return dataclass_replace(catalog,repository_selectors=selectors)


def replace(value,**changes):
    if isinstance(value,EvidenceCatalog) and 'families' in changes and 'repository_selectors' not in changes:
        changes['repository_selectors']=declarations(changes['families'])
    return dataclass_replace(value,**changes)


def wrapper_dispatch_catalog(context):
    """A disposable candidate-owned oracle isolates wrapper dispatch from policy."""
    from gepetto_devinfra.quality.contracts import (EvidenceFamily,EvidenceMember,
        EvidenceCategory,ObservationScope,EdgeQuality,MemberRole,MemberDerivation)
    from gepetto_devinfra.quality.catalog import ProviderContext
    family=EvidenceFamily(1,'fixture.wrapper_dispatch','The synthetic candidate oracle executes through the wrapper.',
        'E3',EvidenceCategory.PRODUCT,ObservationScope.NOT_ASSESSED,
        ('Gepetto/E3/devtools/provenance.py',),EdgeQuality.EXPLICIT,None,True,False,
        (EvidenceMember('pytest:Gepetto/tests/test_wrapper_dispatch.py','pytest',MemberRole.ORACLE,MemberDerivation.INDEPENDENT,True),))
    return fixture_catalog(2,(family,),(ProviderContext('pytest',context),),())
