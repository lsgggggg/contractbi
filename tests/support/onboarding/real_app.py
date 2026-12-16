"""onboarding consumers of the real application app and runtime native runtime lease.

Only inputs and trusted installer configuration are prepared here. No captured
graph, in-memory repository, synthetic credential store or permission gate is
injected. Expected results stay in the independent signed onboarding oracle.
"""
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

from application.default_app import (
    BASE, PRODUCT, authenticate, artifact, current_policy, installation_snapshot,
    local_app, normal_server, private_credentials, record_safe, runtime_data,
)
from openbi.domain.contracts import (
    CatalogApproval, CatalogInspectInput, CatalogPublishInput, PolicyRelease,
    PolicyPublishInput, RequestProposal, ResourceRegisterInput, SessionCreateInput,
    StructuredSubmission, StructuredPayload, WorkspaceCreateInput,
)
from openbi.domain.hashing import bytes_hash, canonical_json, content_hash
from openbi.runtime.admin_cli import validate_reply
from openbi.storage import Artifacts
from openbi.storage.repositories import envelope

ORACLE = json.loads((PRODUCT / 'tests/fixtures/onboarding/oracle.json').read_text())


def ipc(local, operation, request, workspace='w_demo', *, session=None, wrong_nonce=False):
    message = {'operation': operation, 'input': request.model_dump(mode='json'),
        'instance_nonce': 'incorrect' if wrong_nonce else local.installation.identity.instance_nonce,
        'session_id': session or local.installation.admin_ref, 'workspace_id': workspace}
    result = subprocess.run([sys.executable, '-m', 'openbi.runtime.ipc_client',
        '--timeout-seconds', '60'],
        cwd=local.runtime.path, input=canonical_json(message).decode() + '\n',
        text=True, capture_output=True, timeout=75)
    assert result.returncode == 0, 'owned native IPC client did not finish'
    return validate_reply(operation, json.loads(result.stdout))


def register(local, workspace, identifier, path, kind):
    answer = ipc(local, 'resource.register', ResourceRegisterInput(resource_id=identifier,
        workspace_id=workspace, kind=kind, absolute_path=str(path),
        expected_file_hash=bytes_hash(path.read_bytes())), workspace)
    assert answer['ok'], answer
    assert 'canonical_path' not in answer['data']
    return answer['data']


def confirm(local, receipt, workspace='w_demo'):
    reviewed = ipc(local, 'catalog.inspect', CatalogInspectInput(draft_id=receipt['catalog_draft_id']), workspace)
    assert reviewed['ok'] and reviewed['data']['diagnostics'] == [], reviewed
    draft = reviewed['data']['draft']
    approved = ipc(local, 'catalog.confirm', CatalogApproval(draft_id=draft['draft_id'],
        draft_hash=draft['content_hash'], contract_ids=draft['contract_ids'],
        evidence_ids=sorted({e['evidence_id'] for c in reviewed['data']['contracts'] for e in c['evidence']}),
        decision='confirm', note='Explicit independent onboarding review of names, units, grain and coverage'), workspace)
    assert approved['ok'], approved
    return CatalogPublishInput(draft_id=draft['draft_id'],
        confirmation_id=approved['data']['confirmation_id'], base_catalog_release_id=None), reviewed['data']


def policy(local, workspace, raw, base=1):
    raw = deepcopy(raw)
    raw.update(workspace_id=workspace, object_id='policy_onboarding_' + uuid4().hex, version=base + 1)
    raw['content_hash'] = content_hash('policy_release', raw)
    answer = ipc(local, 'policy.publish', PolicyPublishInput(base_policy_version=base,
        policy=PolicyRelease.model_validate(raw)), workspace)
    assert answer['ok'], answer
    return answer['data']


def pack(local, workspace, directory, *, data=None, kind='csv'):
    """Register new controlled inputs; map configuration only at trusted installer."""
    directory = Path(directory)
    manifest = json.loads((directory / 'pack.yaml').read_text())
    for template in manifest['contracts']:
        template['workspace_id'] = workspace
    manifest['policy_template']['workspace_id'] = workspace
    manifest['policy_template']['content_hash'] = content_hash('policy_release', manifest['policy_template'])
    (directory / 'pack.yaml').write_bytes(canonical_json(manifest))
    created = ipc(local, 'workspace.create', WorkspaceCreateInput(workspace_id=workspace,
        label='Synthetic independent onboarding input',
        kind='synthetic_demo' if manifest['policy_template']['synthetic_only'] else 'private'))
    assert created['ok'], created
    config = json.loads((directory / 'semantic/catalog.json').read_text())
    config.update(workspace_id=workspace, dimensions=manifest['dimensions'])
    config['content_hash'] = content_hash('catalog_release', config)
    (directory / 'semantic/catalog.json').write_bytes(canonical_json(config))
    refs = [('res_data', data or directory / manifest['files'][-1]['relative_path'], kind),
            ('res_manifest', directory / 'pack.yaml', 'manifest'),
            ('res_configuration', directory / 'semantic/catalog.json', 'manifest')]
    for ref, path, resource_kind in refs:
        register(local, workspace, ref, path, resource_kind)
    # This is the documented trusted Python installer mapping, not a HTTP field
    # or injected service implementation. IPC handlers read it per request.
    local.installation.administration.configurations[(workspace, 'res_manifest')] = 'res_configuration'
    return manifest


def published(local, workspace, manifest):
    from openbi.domain.contracts import ImportInput
    imported = ipc(local, 'data.import', ImportInput(resource_ref='res_data', manifest_ref='res_manifest'), workspace)
    assert imported['ok'] and not imported['data']['reused'], imported
    policy(local, workspace, manifest['policy_template'])
    request, reviewed = confirm(local, imported['data'], workspace)
    released = ipc(local, 'catalog.publish', request, workspace)
    assert released['ok'] and released['data']['active'], released
    return imported['data'], reviewed, released['data']


def observe_driver(local, external, slug):
    from execution.driver_spy import DriverSpy
    log = Path(external) / (slug + '-driver.jsonl')
    local.service.queries.driver_factory = DriverSpy(str(log), uuid4().hex, case_id=slug)
    return log


def export_graph(local, workspace, receipt, release_id, slug):
    """Private downstream copy of actually committed objects and analysis bytes."""
    from openbi.domain.contracts import CatalogRelease, ContractRecord, SourceSnapshot, ConnectionSpec
    repository = local.installation.administration.services(local.installation.context(workspace)).imports.repository
    source = repository.snapshot(workspace, receipt['source_snapshot_id'])
    catalog = stored(local, workspace, 'catalog_release', release_id, CatalogRelease)
    contracts = repository.contracts(workspace, catalog.contract_ids)
    connection = stored(local, workspace, 'connection_spec', source.connection_id, ConnectionSpec)
    from openbi.storage.ingestion import analysis_key
    expected_hash = bytes_hash(repository.content(workspace, analysis_key(source.object_id)))
    analysis = repository.analysis_path(workspace, source.object_id)
    data = analysis.read_bytes()
    assert bytes_hash(data) == expected_hash
    destination = Path(os.environ['OPENBI_RUN_DIR']) / 'downstream-integrated' / (slug + '-' + uuid4().hex)
    destination.mkdir(parents=True, exist_ok=False)
    objects = {'origin': 'application default app, real storage committed import and confirmed publication',
        'connection': connection.model_dump(mode='json'), 'snapshot': source.model_dump(mode='json'),
        'catalog_release': catalog.model_dump(mode='json'),
        'confirmed_contracts': [c.model_dump(mode='json') for c in contracts], 'import_receipt': receipt}
    with local.installation.db.transaction(write=False) as transaction:
        objects['policy'] = local.installation.auth.policy(transaction, workspace).model_dump(mode='json')
    definitions = []
    for reference in {e.evidence_id: e for c in contracts for e in c.evidence}.values():
        evidence = repository.evidence(workspace, reference.evidence_id)
        raw = repository.content(workspace, evidence.content_artifact_id)
        assert bytes_hash(raw) == evidence.content_hash == reference.content_hash
        definitions.append({'evidence': evidence.model_dump(mode='json'), 'content': json.loads(raw)})
    objects['evidence_contents'] = definitions
    (destination / 'objects.json').write_bytes(canonical_json(objects))
    (destination / 'data.duckdb').write_bytes(data)
    index = {'objects_hash': bytes_hash((destination / 'objects.json').read_bytes()),
        'analysis_hash': expected_hash, 'source_hash': source.content_hash,
        'rows': sum(t.row_count for t in source.tables), 'data_revision': source.data_revision,
        'source_snapshot_id': source.object_id, 'catalog_release_id': catalog.object_id}
    (destination / 'index.json').write_bytes(canonical_json(index))
    return {'ref': destination.relative_to(Path(os.environ["OPENBI_RUN_DIR"])).as_posix(), **index}


def query(client, workspace, proposal, expected, *, timeout=60, trace=None):
    from execution.driver_spy import analysis_calls
    initial_calls = len(analysis_calls(trace)) if trace is not None else None
    proposal = deepcopy(proposal)
    proposal['workspace_id'] = workspace
    proposal['object_id'] = 'proposal_onboarding_' + uuid4().hex
    submission = StructuredSubmission(**envelope('request_submission', 'submission_onboarding_' + uuid4().hex, workspace),
        mode='structured', payload=StructuredPayload(proposal=RequestProposal.model_validate(proposal)),
        locale='zh-CN', output_mode='both')
    base = '/api/v1/workspaces/' + workspace
    response = client.post(base + '/requests', json=submission.model_dump(mode='json'),
        headers={'Idempotency-Key': 'onboarding-' + uuid4().hex})
    assert response.status_code == 202, response.status_code
    job_id = response.json()['object_id']
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        response = client.get(base + '/jobs/' + job_id)
        assert response.status_code == 200
        job = response.json()
        if job['state'] in {'completed', 'failed', 'cancelled', 'interrupted'}:
            break
        sleep(.02)
    else:
        raise AssertionError('real execution query did not reach a terminal state')
    if expected.get('expected_outcome') == 'rejected':
        assert job['state'] == 'failed' and job['error']['code'] == expected['error'], job
        assert job['outputs']['result_ids'] == [] and job['outputs']['version_id'] is None
        if trace is not None:
            assert len(analysis_calls(trace)) == initial_calls
        return {'job_id': job_id, 'state': job['state'], 'error': job['error']['code']}
    assert job['state'] == 'completed' and job['outcome'] == 'answered', job
    response = client.get(base + '/results/' + job['outputs']['result_ids'][0])
    assert response.status_code == 200
    result = response.json()
    for field, key in [('rows', 'expected_rows'), ('columns', 'expected_columns'),
                       ('completeness', 'completeness'), ('cell_quality', 'cell_quality')]:
        assert result[field] == expected[key], (field, result[field], expected[key])
    facts = client.get(base + '/facts/' + job['outputs']['fact_set_id'])
    assert facts.status_code == 200 and facts.json()['result_id'] == result['object_id']
    if 'facts' in expected:
        assert facts.json()['facts'] == expected['facts']
    if 'scalar_fact' in expected:
        assert [f['value'] for f in facts.json()['facts']] == [expected['scalar_fact']]
    if expected.get('aggregate_fact', 'not_specified') is None:
        assert all(f['kind'] != 'scalar' for f in facts.json()['facts'])
    view = client.get(base + '/dashboards/' + job['outputs']['document_id'])
    assert view.status_code == 200
    assert all(e['redacted'] and e['sql_template'] is None for e in view.json()['evidence'])
    if trace is not None:
        calls = analysis_calls(trace)[initial_calls:]
        assert calls and all('secret_cost' not in c['sql'] for c in calls)
    return {'job_id': job_id, 'result_id': result['object_id'], 'source_snapshot_id': result['pins']['source_snapshot_id'],
            'rows': result['rows'], 'columns': result['columns'], 'completeness': result['completeness'],
            'facts': facts.json()['facts']}


def stored(local, workspace, kind, identifier, expected):
    with local.installation.db.transaction(write=False) as connection:
        return Artifacts(local.installation.db, connection).get(workspace, kind, identifier, expected)


def copy_pack(runtime, name, slug):
    destination = runtime.path / 'inputs' / slug
    shutil.copytree(PRODUCT / 'samples' / name, destination)
    return destination
