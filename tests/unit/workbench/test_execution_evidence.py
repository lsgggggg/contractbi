"""Typed diagnostic-store controls; these do not earn real browser credit."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

import pytest

from openbi.domain.contracts import ExecutionRecord
from openbi.domain.hashing import bytes_hash, canonical_json
from tests.fixtures.contracts.build_fixtures import fixtures
from tests.support.workbench.execution_evidence import ExecutionObserver


@pytest.fixture
def store(tmp_path):
    runtime = tmp_path / 'runtime'
    (runtime / 'artifacts').mkdir(parents=True)
    with sqlite3.connect(runtime / 'state.sqlite3') as db:
        db.executescript('''
            CREATE TABLE artifacts (workspace_id TEXT,artifact_id TEXT,storage_ref TEXT,file_hash TEXT,kind TEXT,available INT);
            CREATE TABLE jobs (workspace_id TEXT,job_id TEXT,snapshot TEXT);
            CREATE TABLE job_events (workspace_id TEXT,job_id TEXT,seq INT,snapshot TEXT);
        ''')
    return runtime


def execution(runtime, state, *, reference=None, wrong_hash=False):
    value = deepcopy(fixtures()['ExecutionRecord'])
    value.update(state=state, result_id=None, observed_rows=0, materialized_rows=0, observed_bytes=0)
    value['ended_at'] = None if state == 'running' else value['ended_at']
    value['error'] = None if state == 'running' else {
        'code': 'query_timeout', 'retryable': True, 'message_key': 'query_timeout', 'safe_context': {}}
    dto = ExecutionRecord.model_validate(value)
    raw = canonical_json({'payload': dto.model_dump(mode='json')})
    file = runtime / 'artifacts' / (state + '.json')
    file.write_bytes(raw)
    with sqlite3.connect(runtime / 'state.sqlite3') as db:
        db.execute('INSERT INTO artifacts VALUES (?,?,?,?,?,?)', ('w_demo', 'exec1_' + state,
                   reference or file.name, 'sha256:' + '0' * 64 if wrong_hash else bytes_hash(raw), 'execution_record', 1))
    return dto


def test_failed_record_and_real_stage_dtos_survive_cleanup_exception(store, tmp_path):
    running = execution(store, 'running')
    job = deepcopy(fixtures()['JobSnapshot'])
    job.update(state='running', outcome=None, last_seq=1)
    event = deepcopy(fixtures()['TaskEvent'])
    event.update(state='running', seq=1, stage='executing', artifact_ref=None)
    with sqlite3.connect(store / 'state.sqlite3') as db:
        db.execute('INSERT INTO jobs VALUES (?,?,?)', ('w_demo', 'job1', json.dumps(job)))
        db.execute('INSERT INTO job_events VALUES (?,?,?,?)', ('w_demo', 'job1', 1, json.dumps(event)))
    output = tmp_path / 'evidence'
    with pytest.raises(RuntimeError, match='browser assertion'):
        with ExecutionObserver(store, output) as observer:
            failed = execution(store, 'failed')
            event.update(object_id='event2', state='failed', seq=2, stage='terminal', kind='error', error=failed.model_dump(mode='json')['error'])
            with sqlite3.connect(store / 'state.sqlite3') as db:
                db.execute('INSERT INTO job_events VALUES (?,?,?,?)', ('w_demo', 'job1', 2, json.dumps(event)))
            raise RuntimeError('browser assertion')
    index = json.loads((output / 'index.json').read_text())
    assert index['reason'] == 'before-lease-cleanup' and index['errors'] == []
    records = [item for item in index['records'] if item['kind'] == 'execution_record']
    observed = [ExecutionRecord.model_validate_json((output / item['reference']).read_bytes()) for item in records]
    assert observed == [running, failed]
    assert {item['stage'] for item in index['records'] if item['kind'] == 'task_event'} == {'executing', 'terminal'}
    assert all(item['job_id'] == 'job1' for item in index['records'])
    assert records[-1]['error_code'] == 'query_timeout'
    assert bytes_hash((output / records[-1]['reference']).read_bytes()) == records[-1]['dto_hash']
    original = (output / records[-1]['stored_reference']).read_bytes()
    assert bytes_hash(original) == records[-1]['stored_hash']
    assert ExecutionRecord.model_validate(json.loads(original)['payload']) == failed


def test_observer_is_read_only_and_deduplicates_unchanged_records(store, tmp_path):
    execution(store, 'running')
    before = {p.name: bytes_hash(p.read_bytes()) for p in store.rglob('*') if p.is_file()}
    with ExecutionObserver(store, tmp_path / 'evidence') as observer:
        observer.capture('unchanged')
    after = {p.name: bytes_hash(p.read_bytes()) for p in store.rglob('*') if p.is_file()}
    assert before == after
    assert len(observer.records) == 1 and observer.errors == []


@pytest.mark.parametrize('reference,wrong_hash,error', [
    ('../outside.json', False, 'execution_artifact_reference_escape'),
    (None, True, 'execution_artifact_hash_mismatch'),
])
def test_corrupt_or_escaping_artifacts_remain_visible_collection_failures(store, tmp_path, reference, wrong_hash, error):
    execution(store, 'failed', reference=reference, wrong_hash=wrong_hash)
    with ExecutionObserver(store, tmp_path / 'evidence') as observer:
        pass
    assert observer.records == []
    assert observer.errors and all(item['message'] == error for item in observer.errors)
