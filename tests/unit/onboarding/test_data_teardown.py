"""A reply is insufficient: actual close, clean exit and one total deadline."""
from dataclasses import replace
import multiprocessing
import os
import pytest

from fixtures import LIMITS, source_inputs
from teardown_workers import Fault, ObservedContext, read_stages
from openbi.connections import duckdb_source as data
from openbi.connections.errors import IngestionError


def setup(monkeypatch, tmp_path, **faults):
    fault = Fault(log=str(tmp_path / 'stages.jsonl'), **faults)
    context = ObservedContext(fault)
    monkeypatch.setattr(data.multiprocessing, 'get_context', lambda method: context)
    _, tables = source_inputs('parcel-demo')
    return context, tables


def reaped(context):
    assert context.pids
    assert all(row['alive'] is False for row in context.joins[-1:])
    for pid in context.pids:
        with pytest.raises(ProcessLookupError): os.kill(pid, 0)
    assert not set(context.pids) & {child.pid for child in multiprocessing.active_children()}


def test_success_waits_for_real_close(monkeypatch, tmp_path):
    context, tables = setup(monkeypatch, tmp_path, close_seconds=2.5)
    path = tmp_path / 'slow-close.duckdb'
    answer = data.controlled_database('write', path, tables, LIMITS)
    assert answer == tables
    stages = read_stages(context.fault.log)
    assert [r['status'] for r in stages if r['stage'] == 'reply'] == ['ok']
    assert any(r['stage'] == 'close_completed' for r in stages)
    assert next(r['at'] for r in stages if r['stage'] == 'close_completed') <= next(r['at'] for r in stages if r['stage'] == 'reply')
    import duckdb
    with duckdb.connect(str(path), read_only=True) as connection:
        assert connection.execute('SELECT count(*), sum(parcel_units) FROM parcel_receipts').fetchone() == (4, 17)
    # Both directions use genuine spawned workers with primitive payloads.
    empty = tuple(replace(t, rows=()) for t in tables)
    assert data.controlled_database('scan', path, empty, LIMITS) == tables
    forbidden = ('openbi.domain', 'pydantic', 'openbi.config', 'openbi.storage',
                 'openbi.api', 'openbi.runtime', 'uvicorn')
    workers = [r for r in read_stages(context.fault.log) if r['stage'] == 'worker_returned']
    assert len(workers) == 2
    for worker in workers:
        assert worker['main_file'] is None
        assert 'openbi.connections.data_worker' in worker['modules']
        assert not [m for m in worker['modules'] if any(m == prefix or m.startswith(prefix + '.') for prefix in forbidden)]
    # Retained contract contracts and primary-key validation reject malformed replies
    # before any TableData can be returned; neither schema nor limits is trusted.
    good = tuple(t.rows for t in tables)
    assert data._validated_reply('write', good, tables, LIMITS) == tables
    duplicate = tuple((rows[0], rows[0]) for rows in good)
    missing = tuple(({**rows[0], 'unapproved': 1},) for rows in good)
    for value in ((), list(good), duplicate, missing, tuple(({},) for _ in tables)):
        with pytest.raises(IngestionError, match='controlled import failed'):
            data._validated_reply('scan', value, tables, LIMITS)
    reaped(context)


def test_ok_reply_nonzero_exit_is_rejected(monkeypatch, tmp_path):
    context, tables = setup(monkeypatch, tmp_path, exit_code=7)
    with pytest.raises(IngestionError, match='controlled import failed'):
        data.controlled_database('write', tmp_path / 'nonzero.duckdb', tables, LIMITS)
    assert [r['status'] for r in read_stages(context.fault.log) if r['stage'] == 'reply'] == ['ok']
    assert context.joins[-1]['exitcode'] == 7
    reaped(context)


def test_error_reply_zero_exit_is_rejected(monkeypatch, tmp_path):
    context, tables = setup(monkeypatch, tmp_path)
    duplicate = replace(tables[0], table=tables[0].table.model_copy(update={'table_id': 't_duplicate'}))
    with pytest.raises(IngestionError, match='controlled import failed'):
        data.controlled_database('write', tmp_path / 'error.duckdb', (*tables, duplicate), LIMITS)
    assert [r['status'] for r in read_stages(context.fault.log) if r['stage'] == 'reply'] == ['error']
    assert context.joins[-1]['exitcode'] == 0
    reaped(context)


def test_teardown_expiry_kills_term_ignoring_child(monkeypatch, tmp_path):
    context, tables = setup(monkeypatch, tmp_path, exit_seconds=2 * data.DEFAULT_DATA_TIMEOUT_SECONDS, ignore_term=True)
    with pytest.raises(IngestionError, match='controlled import timeout'):
        data.controlled_database('write', tmp_path / 'expiry.duckdb', tables, LIMITS)
    stages = read_stages(context.fault.log)
    assert [r['status'] for r in stages if r['stage'] == 'reply'] == ['ok']
    assert any(r['stage'] == 'close_completed' for r in stages)
    assert any(r['stage'] == 'exit_pending' for r in stages)
    reaped(context)


def test_startup_spends_the_same_deadline(monkeypatch, tmp_path):
    context, tables = setup(monkeypatch, tmp_path, observe_ready_before_start_returns=True)
    path = tmp_path / 'startup.duckdb'
    timeout = .000001
    with pytest.raises(IngestionError, match='controlled import timeout'):
        data.controlled_database('write', path, tables, LIMITS, timeout)
    assert context.ready.is_set() and context.startup_elapsed > timeout
    assert context.polls == [] and not path.exists()
    assert [r['stage'] for r in read_stages(context.fault.log)] == ['worker_started']
    reaped(context)


def test_no_reply_child_exit_is_rejected(monkeypatch, tmp_path):
    context, tables = setup(monkeypatch, tmp_path, early_exit=True)
    with pytest.raises(IngestionError, match='controlled import interrupted'):
        data.controlled_database('write', tmp_path / 'no-reply.duckdb', tables, LIMITS)
    assert not [r for r in read_stages(context.fault.log) if r['stage'] == 'reply']
    assert not (tmp_path / 'no-reply.duckdb').exists()
    reaped(context)


def test_native_close_failure_is_rejected(monkeypatch, tmp_path):
    context, tables = setup(monkeypatch, tmp_path, close_error=True)
    with pytest.raises(IngestionError, match='controlled import failed'):
        data.controlled_database('write', tmp_path / 'close-failure.duckdb', tables, LIMITS)
    assert [r['status'] for r in read_stages(context.fault.log) if r['stage'] == 'reply'] == ['error']
    assert context.joins[-1]['exitcode'] == 0
    reaped(context)
