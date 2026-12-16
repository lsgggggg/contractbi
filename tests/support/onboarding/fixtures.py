"""Independent input assembly using contract DTOs; no expected values from product."""
from __future__ import annotations
import json
from pathlib import Path
from openbi.domain.contracts import (
    ConnectionSpec, PhysicalTable, PhysicalColumn, ImportLimits, AccessContext,
    ContractRecord, CatalogDraft, EvidenceRecord, EvidenceArtifact, EvidenceRef,
    CatalogApproval, ConfirmationRecord, PolicyRelease, Provenance, ContentArtifact, ContentArtifactRecord,
)
from openbi.domain.hashing import bytes_hash, canonical_json, content_hash
from openbi.connections.csv_import import parse_csv
from openbi.connections.snapshot import snapshot
from memory_repository import MemoryRepository
from openbi.catalog.metrics import parse_configuration, CONFIGURATION_SCOPE

PRODUCT = Path(__file__).resolve().parents[3]
LIMITS = ImportLimits(bytes=5*1024*1024, rows=10000, columns=64)
CLOCK = '2026-09-30T16:00:00Z'


def raw_pack(name='energy-demo'): return json.loads((PRODUCT/'samples'/name/'pack.yaml').read_text())


def configuration_input(name='energy-demo'):
    return parse_configuration((PRODUCT/'samples'/name/'semantic/catalog.json').read_bytes())


def source_inputs(name='energy-demo', workspace='w_demo', include_hidden=False):
    pack = raw_pack(name)
    columns = pack['columns']
    tables=[]
    for file in pack['files']:
        tid=file['table_id']; declared=[c for c in columns if c['table_id']==tid]
        table = PhysicalTable(table_id=tid, physical_schema='main', physical_name=Path(file['relative_path']).stem,
            columns=[PhysicalColumn(**{k:c[k] for k in ('column_id','physical_name','logical_type','nullable')}) for c in declared],
            primary_key=next(p['column_ids'] for p in pack['primary_keys'] if p['table_id']==tid), row_count=None, uniqueness='unknown')
        tables.append(table)
    connection = ConnectionSpec(schema_version='openbi/connection_spec/v1',object_id='conn_fixture',workspace_id=workspace,
        provenance=Provenance(origin='synthetic',producer='independent_fixture',parents=[]),kind='csv_import',location_ref='res_data',
        scope=[{'table_id':t.table_id,'column_ids':[c.column_id for c in t.columns]} for t in tables],read_only=True,sample_limit=0,egress='none')
    data = tuple(parse_csv((PRODUCT/'samples'/name/file['relative_path']).read_bytes(), t, connection, LIMITS,
        tuple((c['column_id'],c['unit']) for c in columns if c['table_id']==t.table_id)) for t,file in zip(tables,pack['files']))
    return connection,data


def context(workspace='w_demo', actor='owner1', identity='local_owner'):
    return AccessContext(schema_version='openbi/access_context/v1', object_id='ctx_fixture', workspace_id=workspace,
        provenance=Provenance(origin='derived',producer='trusted_test_adapter',parents=[]),actor_id=actor,groups=[],attributes=[],
        auth_version=1,policy_version=1,permission_fingerprint=bytes_hash(b'trusted fixture'),identity_mode=identity)


def catalog_inputs(name='parcel-demo', workspace='w_demo'):
    pack=raw_pack(name); connection,tables=source_inputs(name,workspace)
    source=snapshot(connection,tables,'snap_fixture',CLOCK)
    repository=MemoryRepository(workspace=workspace,kind='synthetic_demo' if name=='energy-demo' else 'private')
    policy=pack['policy_template'];policy['workspace_id']=workspace
    policy['content_hash']=content_hash('policy_release',policy)
    repository.current_policy=PolicyRelease.model_validate_json(canonical_json(policy))
    evidence_bytes=canonical_json({'source_hash':source.content_hash,
        'declared_units':[[c['table_id'],c['column_id'],c['unit']] for c in pack['columns']],
        'declared_domains':{d['dimension_id']:d['entity_domain'] for d in pack['dimensions']},
        'observed_unit_values':['kWh','kWh','kWh'] if name=='energy-demo' else []})
    evidence=EvidenceRecord(evidence_id='ev_fixture',kind='full_scan',content_hash=bytes_hash(evidence_bytes),scope='approved source full scan',
        observed_at=CLOCK,content_artifact_id='content_fixture',visibility='admin')
    repository.put_artifact(EvidenceArtifact(record_id=evidence.evidence_id,workspace_id=workspace,record_type='evidence_record',
        content_hash=content_hash('evidence_record',evidence.model_dump(mode='json')),payload=evidence))
    repository.blobs[(workspace,'content_fixture')]=evidence_bytes
    contracts=[]
    for template in pack['contracts']:
        template.update(workspace_id=workspace,source_snapshot_id=source.object_id,evidence=[{
            'evidence_id':evidence.evidence_id,'kind':evidence.kind,'content_hash':evidence.content_hash,
            'scope':evidence.scope,'observed_at':evidence.observed_at}])
        contracts.append(ContractRecord.model_validate_json(canonical_json(template)))
    draft=CatalogDraft(draft_id='draft_fixture',source_snapshot_id=source.object_id,contract_ids=[c.object_id for c in contracts],
        dimensions=pack['dimensions'],content_hash=source.content_hash,state='draft')
    draft=draft.model_copy(update={'content_hash':content_hash('catalog_draft',draft.model_dump(mode='json'))})
    configuration=configuration_input(name).model_dump(mode='json')
    configuration.update(workspace_id=workspace,source_snapshot_id=source.object_id,contract_ids=draft.contract_ids)
    configuration['content_hash']=content_hash('catalog_release',configuration)
    configuration_bytes=canonical_json(parse_configuration(canonical_json(configuration)).model_dump(mode='json'))
    definition=EvidenceRecord(evidence_id='ev_configuration',kind='definition',content_hash=bytes_hash(configuration_bytes),
        scope=CONFIGURATION_SCOPE,observed_at=CLOCK,content_artifact_id='content_configuration',visibility='admin')
    repository.put_artifact(EvidenceArtifact(record_id=definition.evidence_id,workspace_id=workspace,record_type='evidence_record',
        content_hash=content_hash('evidence_record',definition.model_dump(mode='json')),payload=definition))
    metadata=ContentArtifact(content_hash=definition.content_hash,media_type='application/json')
    repository.put_artifact(ContentArtifactRecord(record_id='content_configuration',workspace_id=workspace,record_type='content_artifact',
        content_hash=content_hash('content_artifact',metadata.model_dump(mode='json')),payload=metadata),configuration_bytes)
    ref=EvidenceRef(evidence_id=definition.evidence_id,kind='definition',content_hash=definition.content_hash,
        scope=definition.scope,observed_at=CLOCK)
    contracts=[c.model_copy(update={'evidence':[*c.evidence,ref]}) for c in contracts]
    repository.snapshots[source.object_id]=source;repository.drafts[draft.draft_id]=draft
    for c in contracts: repository.contract_map[c.object_id]=c
    approval=CatalogApproval(draft_id=draft.draft_id,draft_hash=draft.content_hash,contract_ids=draft.contract_ids,
        evidence_ids=[evidence.evidence_id,definition.evidence_id],decision='confirm',note='核对名称、类型、单位、覆盖与手算定义')
    return repository,context(workspace),draft,contracts,ConfirmationRecord(approval=approval,approved_by='owner1',approved_at=CLOCK)
