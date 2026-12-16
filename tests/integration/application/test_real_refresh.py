"""Real execution recomputation/storage CAS; trusted initial resource/identity fixture only."""
import shutil

import pytest
from sqlalchemy import func, select

from tests.integration.application.test_real_query import real_harness
from application.barriers import Barrier
from openbi.domain.contracts import (
    CatalogRelease, ContractRecord, DocumentVersion, EditProposal, QueryRecipe,
    RefreshRequest, ResourceRecord, ResultEnvelope, SourceSnapshot,
)
from openbi.domain.hashing import bytes_hash, canonical_json, content_hash
from openbi.storage import Artifacts, Jobs, Recipes
from openbi.storage import models as m
from openbi.storage.errors import StateError
from openbi.storage.repositories import envelope


def body(job, revision=1, target=None):
    return RefreshRequest(base_version_id=job.outputs.version_id,
        expected_binding_revision=revision, target=target or {'kind': 'same_snapshot'})


def view(h, job):
    answer = h.service.bindings.read_view(job.outputs.document_id, h.context)
    assert answer.kind == 'ok', answer
    return answer.value


def state(h):
    with h.state.db.transaction(write=False) as connection:
        return {
            'versions': connection.execute(select(func.count()).select_from(m.document_versions)).scalar(),
            'recipes': connection.execute(select(func.count()).select_from(m.query_recipes)).scalar(),
            'results': connection.execute(select(func.count()).select_from(m.artifacts).where(
                m.artifacts.c.kind == 'result_envelope')).scalar(),
            'jobs': connection.execute(select(func.count()).select_from(m.jobs)).scalar(),
        }


def immutable(h, original):
    current = view(h, original)
    with h.state.db.transaction(write=False) as connection:
        recipe = Recipes(h.state.db, connection).get('w_demo', current.binding.entries[0].recipe_id)
    return canonical_json(current.version.model_dump(mode='json')), canonical_json(recipe.model_dump(mode='json'))


def check_refresh(h, original, refreshed, before, record_property, *, mode='same_snapshot'):
    assert refreshed.state == 'completed' and refreshed.outcome == 'answered', refreshed
    assert refreshed.outputs.document_id == original.outputs.document_id
    assert refreshed.outputs.version_id == original.outputs.version_id
    assert refreshed.outputs.plan_id != original.outputs.plan_id
    assert refreshed.outputs.result_ids != original.outputs.result_ids
    assert refreshed.outputs.run_binding_id != original.outputs.run_binding_id
    assert immutable(h, original) == before
    current = view(h, original)
    assert current.binding.job_id == refreshed.object_id
    assert current.binding.revision == 2 and current.binding.base_binding_revision == 1
    assert current.binding.mode == mode
    entry = current.binding.entries[0]
    assert current.results[0].rows == [['38.00']]
    assert current.facts[0].facts[0].value == '38.00'
    assert entry.document_query_id == current.version.document_snapshot.widgets[0].query_id
    assert entry.query_id != entry.document_query_id
    assert entry.result_id == current.results[0].object_id
    assert entry.execution_id == current.results[0].execution_id
    assert entry.pins == current.results[0].pins
    assert entry.data_revision == current.results[0].data_revision
    assert len(h.executors) == 2 and all(item.last_child_exit == 0 for item in h.executors)
    assert h.executors[0].job_id == original.object_id and h.executors[1].job_id == refreshed.object_id
    assert h.components[-1][2].planner.request_id == refreshed.request_id
    record_property('real_refresh', {
        'scope': 'real storage/execution/workbench; initial identity/resource graph is a trusted fixture',
        'default_assembly_app_ready_claim': False, 'mode': mode,
        'initial_job': original.object_id, 'refresh_job': refreshed.object_id,
        'initial_result': original.outputs.result_ids, 'new_result': refreshed.outputs.result_ids,
        'document_id': current.version.dashboard_id, 'unchanged_version': current.version.object_id,
        'version_bytes_hash': bytes_hash(before[0]), 'recipe_bytes_hash': bytes_hash(before[1]),
        'binding_id': current.binding.binding_id, 'revision': current.binding_revision,
        'new_entry': entry.model_dump(mode='json'), 'rows': current.results[0].rows,
        'child_exits': [item.last_child_exit for item in h.executors],
    })
    return current


def target_source(h, *, incompatible=False):
    """Explicit second immutable import of identical logical rows, not a latest alias."""
    old = CatalogRelease.model_validate(h.state.graph['catalog_release_fixture'])
    original = SourceSnapshot.model_validate(h.state.graph['snapshot'])
    fresh = original.model_copy(update={'object_id': 'snap_refresh_target'})
    # Source content/revision describe the approved logical rows; capture ID is separate.
    path = h.state.root / 'second-import.duckdb'
    shutil.copy2(h.state.path, path)
    stat = path.stat()
    resource = ResourceRecord.model_validate({**h.state.resources.record.model_dump(mode='json'),
        'resource_id': 'res_refresh_target', 'canonical_path': str(path),
        'device_id': str(stat.st_dev), 'file_id': str(stat.st_ino), 'content_hash': bytes_hash(path.read_bytes())})
    mapping = {original.object_id: h.state.resources.record, fresh.object_id: resource}

    class ImmutableImports:
        def resolve(self, snapshot, connection):
            assert snapshot.connection_id == connection.object_id
            return mapping[snapshot.object_id]

    h.factory.resources = ImmutableImports()
    contracts = []
    for supplied in h.state.graph['confirmed_contracts_fixture']:
        changed = {**supplied, 'object_id': supplied['object_id'] + '_refresh',
                   'source_snapshot_id': fresh.object_id}
        if incompatible and changed['metric_id'] == 'm_used':
            changed['unit'] = 'MWh'
        contracts.append(ContractRecord.model_validate(changed))
    renamed = {item.metric_id: item.object_id for item in contracts}
    release = {**old.model_dump(mode='json'), 'object_id': 'cat_refresh_target',
        'release_no': old.release_no + 1,
        'source_snapshot_id': fresh.object_id, 'contract_ids': [item.object_id for item in contracts],
        'metrics': [{**item.model_dump(mode='json'), 'contract_id': renamed[item.metric_id]} for item in old.metrics]}
    release['content_hash'] = content_hash('catalog_release', release)
    release = CatalogRelease.model_validate(release)
    with h.state.db.transaction() as connection:
        artifacts = Artifacts(h.state.db, connection)
        artifacts.put(fresh, h.state.acl)
        for item in contracts:
            artifacts.put(item, h.state.acl)
        artifacts.put(release, h.state.acl)
    return {'kind': 'new_source', 'source_snapshot_id': fresh.object_id, 'catalog_release_id': release.object_id}


def test_same_snapshot(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        before = immutable(h, original)
        initial = view(h, original).binding.entries[0]
        refreshed = h.wait(h.service.refresh(h.context, original.outputs.document_id, body(original), 'same').object_id)
        current = check_refresh(h, original, refreshed, before, record_property)
        assert current.binding.entries[0].data_revision == initial.data_revision
        assert current.binding.entries[0].pins == initial.pins


def test_new_source_confirmed(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        before = immutable(h, original)
        target = target_source(h)
        refreshed = h.wait(h.service.refresh(h.context, original.outputs.document_id,
            body(original, target=target), 'new-source').object_id)
        current = check_refresh(h, original, refreshed, before, record_property, mode='new_source')
        assert current.binding.entries[0].pins.source_snapshot_id == target['source_snapshot_id']
        assert current.binding.entries[0].pins.catalog_release_id == target['catalog_release_id']
        # Selecting this target never silently updates the workspace active release.
        assert h.service._catalog(h.context)[0].object_id != target['catalog_release_id']


def test_new_source_incompatible(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        target = target_source(h, incompatible=True)
        before = state(h), immutable(h, original), view(h, original).binding
        with pytest.raises(StateError, match='stale_catalog'):
            h.service.refresh(h.context, original.outputs.document_id, body(original, target=target), 'incompatible')
        assert (state(h), immutable(h, original), view(h, original).binding) == before
        assert len(h.executors) == 1
        record_property('real_refresh', {'target': target, 'error': 'stale_catalog', 'unchanged': before[0]})


def test_concurrent_cas(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        barrier = Barrier()
        h.after_execute = lambda _job, value: barrier.hold() if value.kind == 'ok' else None
        try:
            first = h.service.refresh(h.context, original.outputs.document_id, body(original), 'cas-first')
            barrier.wait()
            second = h.service.refresh(h.context, original.outputs.document_id, body(original), 'cas-second')
        finally:
            barrier.release()
        first, second = h.wait(first.object_id), h.wait(second.object_id)
        assert first.state == 'completed' and second.state == 'failed', (first, second)
        assert second.error.code == 'run_binding_conflict' and not second.outputs.result_ids
        assert len(h.executors) == 3 and all(item.last_child_exit == 0 for item in h.executors)
        assert view(h, original).binding.job_id == first.object_id
        assert state(h)['results'] == 2 and state(h)['versions'] == 1
        record_property('real_refresh', {'winner': first.object_id, 'loser': second.object_id,
            'loser_error': second.error.code, 'counts': state(h), 'child_exits': [item.last_child_exit for item in h.executors]})


def test_idempotent(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        request = body(original)
        first = h.service.refresh(h.context, original.outputs.document_id, request, 'refresh-replay')
        final = h.wait(first.object_id)
        assert final.state == 'completed', final
        assert h.service.refresh(h.context, original.outputs.document_id, request, 'refresh-replay') == final
        with pytest.raises(StateError, match='idempotency_conflict'):
            h.service.refresh(h.context, original.outputs.document_id, body(original, revision=2), 'refresh-replay')
        assert len(h.executors) == 2 and state(h)['jobs'] == 2
        record_property('real_refresh', {'replayed_job': final.object_id, 'real_executions': len(h.executors), 'counts': state(h)})


def test_revoked_before_publish(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        original_binding = view(h, original).binding
        before = state(h)
        barrier = Barrier()
        h.after_execute = lambda _job, value: barrier.hold() if value.kind == 'ok' else None
        try:
            accepted = h.service.refresh(h.context, original.outputs.document_id, body(original), 'revoked')
            barrier.wait()
            h.state.revoke()
        finally:
            barrier.release()
        h.service.scheduler.queue.join()
        with h.state.db.transaction(write=False) as connection:
            failed = Jobs(h.state.db, connection).get('w_demo', accepted.object_id)
        assert failed.state == 'failed' and failed.error.code == 'stale_authorization', failed
        assert not failed.outputs.result_ids and failed.outputs.run_binding_id is None
        after = state(h)
        assert after['results'] == before['results'] and after['versions'] == before['versions']
        current = h.state.auth.resolve_access(h.state.owner_sid, 'w_demo', 'read').value
        revoked_view = h.service.bindings.read_view(original.outputs.document_id, current)
        assert revoked_view.kind == 'ok' and revoked_view.value.refresh.state == 'stale', revoked_view
        assert not revoked_view.value.results and revoked_view.value.binding is None
        assert len(h.executors) == 2 and h.executors[-1].last_child_exit == 0
        record_property('real_refresh', {'failed_job': failed.object_id, 'error': failed.error.code,
            'unchanged_result_count': after['results'], 'initial_binding': original_binding.binding_id,
            'public_view_results': [], 'child_exit': h.executors[-1].last_child_exit})


def test_stale_base(tmp_path, record_property):
    with real_harness(tmp_path) as h:
        original = h.submit('both')
        initial = view(h, original)
        edit = EditProposal(**envelope('edit_proposal', 'edit_new_head', 'w_demo'),
            dashboard_id=original.outputs.document_id, base_version_id=original.outputs.version_id,
            target_widget_id=initial.version.document_snapshot.widgets[0].widget_id,
            action={'kind': 'restyle', 'title': 'Revised title'})
        edited = h.wait(h.service.edit(h.context, original.outputs.document_id, edit, 'new-head').object_id)
        assert edited.state == 'completed' and edited.outputs.version_id != original.outputs.version_id, edited
        before = state(h), view(h, original)
        with pytest.raises(StateError, match='version_conflict'):
            h.service.refresh(h.context, original.outputs.document_id, body(original), 'stale-base')
        assert (state(h), view(h, original)) == before
        assert len(h.executors) == 1
        record_property('real_refresh', {'old_version': original.outputs.version_id,
            'new_head': edited.outputs.version_id, 'error': 'version_conflict', 'counts': state(h)})
