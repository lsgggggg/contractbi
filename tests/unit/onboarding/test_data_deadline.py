import multiprocessing
import pytest
from fixtures import source_inputs, LIMITS
from deadline_workers import delayed_worker, stalled_worker
from openbi.connections import duckdb_source as data
from openbi.connections.errors import IngestionError


def test_slow_startup_import(monkeypatch, tmp_path):
    # This genuine write starts after the old fixed 10-second deadline.
    monkeypatch.setattr(data, '_worker', delayed_worker)
    _, tables = source_inputs()
    result = data.controlled_database('write', tmp_path/'slow.duckdb', tables, LIMITS)
    assert sum(len(t.rows) for t in result) == 15
    assert (tmp_path/'slow.duckdb').is_file()


def test_deadline_terminates_and_rejects_unbounded(monkeypatch, tmp_path):
    _, tables = source_inputs()
    before = {p.pid for p in multiprocessing.active_children()}
    monkeypatch.setattr(data, '_worker', stalled_worker)
    with pytest.raises(IngestionError, match='controlled import timeout'):
        data.controlled_database('write', tmp_path/'stalled.duckdb', tables, LIMITS, .1)
    assert {p.pid for p in multiprocessing.active_children()} <= before
    assert not (tmp_path/'stalled.duckdb').exists()
    for invalid in [0, -1, float('nan'), float('inf'), 61, True]:
        with pytest.raises(IngestionError, match='bounded data deadline'):
            data.controlled_database('write', tmp_path/'invalid.duckdb', tables, LIMITS, invalid)
