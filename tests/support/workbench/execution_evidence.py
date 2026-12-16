"""Read-only native execution/lifecycle observations, saved before lease cleanup.

These are diagnostic DTO copies, never an injected driver or acceptance oracle.
Unobserved driver-internal stages remain unknown.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from time import monotonic

from openbi.domain.contracts import ExecutionRecord, JobSnapshot, TaskEvent
from openbi.domain.hashing import bytes_hash, canonical_json


class ExecutionObserver:
    def __init__(self, runtime: Path, output: Path):
        self.runtime = runtime
        self.output = output
        output.mkdir(mode=0o700, exist_ok=False)
        self.started = monotonic()
        self.last_capture = float('-inf')
        self.seen: set[tuple[str, str, str]] = set()
        self.records: list[dict] = []
        self.errors: list[dict] = []
        self.last_index_counts = None

    def __enter__(self):
        self.capture('lease-entered')
        return self

    def __exit__(self, *_):
        # The caller nests this context inside runtime_data, before its cleanup.
        self.capture('before-lease-cleanup')

    def persist(self, kind, workspace, identifier, dto, *, stored_hash=None, stored_reference=None):
        raw = canonical_json(dto.model_dump(mode='json'))
        digest = bytes_hash(raw)
        key = (kind, workspace, digest)
        if key in self.seen:
            return
        reference = kind + '-' + digest.removeprefix('sha256:') + '.json'
        exported = self.output / reference
        exported.write_bytes(raw)
        exported.chmod(0o600)
        item = {'kind': kind, 'workspace_id': workspace, 'id': identifier,
                'job_id': dto.object_id if kind == 'job_snapshot' else dto.job_id,
                'reference': reference, 'dto_hash': digest, 'stored_hash': stored_hash,
                'stored_reference': stored_reference,
                'state': dto.state, 'observed_at': datetime.now(timezone.utc).isoformat(),
                'elapsed_seconds': monotonic() - self.started}
        if kind == 'task_event':
            item.update(stage=dto.stage, seq=dto.seq, occurred_at=dto.occurred_at)
        if kind == 'execution_record':
            item.update(execution_id=dto.execution_id, query_id=dto.query_id,
                        error_code=dto.error.code if dto.error else None)
        self.records.append(item)
        self.seen.add(key)
        with (self.output / 'timeline.jsonl').open('a') as stream:
            stream.write(json.dumps(item) + '\n')
        (self.output / 'timeline.jsonl').chmod(0o600)

    def capture(self, reason, *, periodic=False):
        if periodic and monotonic() - self.last_capture < .5:
            return
        self.last_capture = monotonic()
        database = self.runtime / 'state.sqlite3'
        observed = datetime.now(timezone.utc).isoformat()
        try:
            if database.exists():
                # URI read-only access preserves the production WAL and writes no state.
                with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=.2)) as db:
                    db.execute('BEGIN')
                    rows = db.execute('SELECT workspace_id,artifact_id,storage_ref,file_hash FROM artifacts '
                                      "WHERE kind='execution_record' AND available=1").fetchall()
                    for workspace, identifier, ref, digest in rows:
                        if ('artifact', workspace, digest) in self.seen:
                            continue
                        file = self.runtime / 'artifacts' / ref
                        if file.resolve() != file or file.parent != self.runtime / 'artifacts':
                            raise ValueError('execution_artifact_reference_escape')
                        raw = file.read_bytes()
                        if bytes_hash(raw) != digest:
                            raise ValueError('execution_artifact_hash_mismatch')
                        value = json.loads(raw)
                        dto = ExecutionRecord.model_validate(value.get('payload', value))
                        original_reference = 'stored-' + digest.removeprefix('sha256:') + '.json'
                        original = self.output / original_reference
                        original.write_bytes(raw)
                        original.chmod(0o600)
                        self.persist('execution_record', workspace, identifier, dto,
                                     stored_hash=digest, stored_reference=original_reference)
                        self.seen.add(('artifact', workspace, digest))
                    for workspace, job, raw in db.execute('SELECT workspace_id,job_id,snapshot FROM jobs'):
                        key = ('job_bytes', workspace, bytes_hash(raw.encode()))
                        if key in self.seen:
                            continue
                        self.persist('job_snapshot', workspace, job, JobSnapshot.model_validate_json(raw))
                        self.seen.add(key)
                    for workspace, job, seq, raw in db.execute(
                            'SELECT workspace_id,job_id,seq,snapshot FROM job_events ORDER BY workspace_id,job_id,seq'):
                        key = ('event_bytes', workspace, bytes_hash(raw.encode()))
                        if key in self.seen:
                            continue
                        self.persist('task_event', workspace, job + ':' + str(seq), TaskEvent.model_validate_json(raw))
                        self.seen.add(key)
        except Exception as error:
            # Collection failure remains visible without replacing the browser assertion.
            self.errors.append({'observed_at': observed, 'reason': reason,
                                'type': type(error).__name__, 'message': str(error)})
        counts = (len(self.records), len(self.errors))
        if periodic and counts == self.last_index_counts:
            return
        value = {'source': 'read-only real persisted contract DTOs', 'reason': reason,
                 'observed_at': observed, 'database_observed': database.exists(),
                 'records': self.records, 'errors': self.errors,
                 'driver_internal_stages': 'not observed; no inferred cold-start cause'}
        staged = self.output / 'index.json.staging'
        staged.write_text(json.dumps(value, indent=2) + '\n')
        staged.chmod(0o600)
        staged.replace(self.output / 'index.json')
        self.last_index_counts = counts
        return value
