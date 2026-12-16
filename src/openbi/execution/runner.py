"""Spawn-isolated read-only DuckDB. Parent owns deadline, cancellation and ACL."""
from __future__ import annotations
import multiprocessing
from math import isfinite
from pathlib import Path
import time
from typing import Protocol
from openbi.domain.contracts import (Ok, Err, ExecutionRecord, ExecutionOutput, AccessContext)
from openbi.domain.protocols import CancellationToken
from openbi.storage.repositories import new_id, now
from openbi.storage.errors import StateError, info
from openbi.compiler.guard import verify
from openbi.compiler.parameters import bind
from openbi.planning.validate import require, SnapshotResources
from openbi.connections.errors import IngestionError
from .limits import Admission, byte_size
from .results import columns, materialize
from .worker import QUERY_STARTUP_BUDGET_MS, connect, worker
from .spawn import start_query_process


class RecordSink(Protocol):
    """Trusted composition persists running/failed evidence, never completes jobs."""
    def __call__(self, record: ExecutionRecord) -> None: ...


class QueryExecutor:
    def __init__(self, compiler, resources: SnapshotResources, resource_files, run_dir: Path,
                 job_id: str, record_sink: RecordSink, *, driver_factory=connect):
        self.compiler, self.resources, self.files = compiler, resources, resource_files
        self.run_dir, self.job_id, self.sink = Path(run_dir), job_id, record_sink
        self.driver_factory = driver_factory
        require(self.run_dir.is_absolute() and self.run_dir.is_dir(), 'unsafe_data_dir')
        self.admission = Admission(compiler.settings.concurrency, compiler.settings.queue_capacity)
        self.last_controls = None
        self.last_child_exit = None
        self.last_child_pid = None
        self.last_startup_started = None
        self.last_ready_at = None
        self.last_phase = None

    def execute(self, bundle, current_context: AccessContext, cancellation: CancellationToken):
        entry = self.compiler._programs.get(bundle.object_id)
        if entry is None:
            return Err(kind='error', error=info('unsafe_sql'))
        approved_bundle, approved_program = entry
        started, execution_id = now(), new_id('exec')
        observed, diagnostic, observed_bytes = [], None, 0
        record = ExecutionRecord(execution_id=execution_id, job_id=self.job_id, query_id=approved_bundle.query_id,
            plan_id=approved_bundle.plan_id, pins=approved_bundle.pins, data_revision=approved_program.metadata.snapshot.data_revision,
            authorization_fingerprint=approved_bundle.authorization_fingerprint, state='running', started_at=started,
            ended_at=None, result_id=None, error=None, observed_rows=0, materialized_rows=0, observed_bytes=0)
        process, pipe, child, entered = None, None, None, False
        phase = 'query_startup'
        self.last_controls = self.last_ready_at = self.last_startup_started = None
        self.last_child_exit = self.last_child_pid = None
        self.last_phase = None
        try:
            program = verify(self.compiler, bundle, current_context)
            record = record.model_copy(update={'data_revision': program.metadata.snapshot.data_revision})
            self.sink(record)
            require(not cancellation.is_cancelled(), 'interrupted')
            resource = self.resources.resolve(program.metadata.snapshot, program.metadata.connection)
            require(resource.workspace_id == current_context.workspace_id and resource.kind == 'duckdb' and
                    resource.read_only, 'access_denied')
            self.files.read(Path(resource.canonical_path), resource)
            self.admission.enter(bundle.timeout_ms / 1000)
            entered = True
            temp = self.run_dir / execution_id
            temp.mkdir(mode=0o700)
            require(not temp.is_symlink(), 'unsafe_data_dir')
            context = multiprocessing.get_context('spawn')
            pipe, child = context.Pipe(duplex=False)
            settings = self.compiler.settings
            configuration = {'threads': str(settings.threads), 'memory_limit': str(settings.memory_mib) + 'MiB',
                'max_temp_directory_size': str(settings.temp_mib) + 'MiB', 'temp_directory': str(temp),
                'autoload_known_extensions': 'false', 'autoinstall_known_extensions': 'false'}
            process = context.Process(target=worker, args=(child, resource.canonical_path, program.sql,
                bind(program.parameters), program.diagnostic_sql, bind(program.diagnostic_parameters),
                program.ir.limit + 1, configuration, self.driver_factory))
            startup_started = time.monotonic()
            self.last_startup_started = startup_started
            startup_deadline = startup_started + QUERY_STARTUP_BUDGET_MS / 1000
            deadline = startup_deadline
            self.last_phase = phase
            def startup_check():
                require(time.monotonic() < startup_deadline, 'query_timeout')
                require(not cancellation.is_cancelled(), 'interrupted')
                with self.compiler.planner.repository.db.transaction(write=False) as transaction:
                    self.compiler.planner.repository.auth.current(transaction, current_context, 'query')

            start_query_process(process, check=startup_check); child.close()
            observed_bytes = byte_size([c.model_dump(mode='json') for c in columns(program)])
            require(observed_bytes <= bundle.max_bytes, 'resource_limit')
            while True:
                # This read shares storage's barrier with policy/session revocation.
                with self.compiler.planner.repository.db.transaction(write=False) as transaction:
                    self.compiler.planner.repository.auth.current(transaction, current_context, 'query')
                if pipe.poll(0.02):
                    try:
                        message = pipe.recv()
                        require(isinstance(message, tuple) and len(message) == 2, 'source_unavailable')
                        tag, payload = message
                    except EOFError:
                        raise StateError('source_unavailable') from None
                    if tag == 'ready':
                        require(phase == 'query_startup', 'source_unavailable')
                        require(isinstance(payload, tuple) and len(payload) == 2, 'source_unavailable')
                        controls, ready_at = payload
                        require(controls == (False, False, False) and
                                type(ready_at) is float and isfinite(ready_at) and
                                startup_started <= ready_at <= time.monotonic(),
                                'source_unavailable')
                        require(ready_at < startup_deadline, 'query_timeout')
                        self.last_controls, self.last_ready_at = controls, ready_at
                        phase = self.last_phase = 'query_execution'
                        deadline = ready_at + bundle.timeout_ms / 1000
                    # Drain a timely readiness report before testing the old
                    # startup bound. Receiving it late cannot renew execution.
                    require(time.monotonic() < deadline, 'query_timeout')
                    require(not cancellation.is_cancelled(), 'interrupted')
                    if tag == 'error':
                        raise StateError(payload)
                    if tag != 'ready':
                        require(phase == 'query_execution', 'source_unavailable')
                    if tag == 'diagnostic':
                        diagnostic = payload
                    elif tag == 'row':
                        observed.append(payload)
                        observed_bytes += byte_size(list(payload[:-2]))
                        require(observed_bytes <= bundle.max_bytes, 'resource_limit')
                    elif tag == 'eof':
                        break
                    else:
                        require(tag == 'ready', 'source_unavailable')
                else:
                    require(time.monotonic() < deadline, 'query_timeout')
                    require(not cancellation.is_cancelled(), 'interrupted')
                    if not process.is_alive() and not pipe.poll():
                        raise StateError('source_unavailable')
            require(diagnostic is not None)
            # EOF is a protocol marker, not process exit: the child still
            # closes its native connection. Await actual exit within the same
            # query deadline, retaining cancellation and current authorization.
            while process.is_alive():
                require(time.monotonic() < deadline, 'query_timeout')
                require(not cancellation.is_cancelled(), 'interrupted')
                with self.compiler.planner.repository.db.transaction(write=False) as transaction:
                    self.compiler.planner.repository.auth.current(transaction, current_context, 'query')
                process.join(timeout=min(0.02, max(0, deadline - time.monotonic())))
            process.join(timeout=0)
            require(time.monotonic() < deadline, 'query_timeout')
            require(not cancellation.is_cancelled(), 'interrupted')
            require(process.exitcode == 0, 'source_unavailable')
            # Source and authorization are rechecked before content materialization.
            self.files.read(Path(resource.canonical_path), resource)
            with self.compiler.planner.repository.db.lock:
                verify(self.compiler, bundle, current_context)
                require(not cancellation.is_cancelled(), 'interrupted')
                result = materialize(program, execution_id, observed, diagnostic, now())
                record = record.model_copy(update={'state': 'completed', 'ended_at': now(),
                    'result_id': result.object_id, 'observed_rows': len(observed),
                    'materialized_rows': result.row_count, 'observed_bytes': observed_bytes})
                return Ok(kind='ok', value=ExecutionOutput(record=record, result=result))
        except (StateError, IngestionError) as error:
            failure = info(error.code)
            if error.code == 'query_timeout':
                failure = failure.model_copy(update={
                    'safe_context': failure.safe_context.model_copy(update={'stage': phase})})
            record = record.model_copy(update={'state': 'cancelled' if error.code == 'interrupted' else 'failed',
                'ended_at': now(), 'error': failure, 'observed_rows': len(observed),
                'materialized_rows': 0, 'observed_bytes': observed_bytes})
            self.sink(record)
            return Err(kind='error', error=failure)
        except (OSError, ValueError):
            record = record.model_copy(update={'state': 'failed', 'ended_at': now(), 'error': info('source_unavailable'),
                'observed_rows': len(observed), 'observed_bytes': observed_bytes})
            self.sink(record)
            return Err(kind='error', error=info('source_unavailable'))
        finally:
            if process is not None and process.pid is not None:
                if process.is_alive():
                    process.terminate(); process.join(timeout=1)
                if process.is_alive():
                    process.kill(); process.join(timeout=1)
                self.last_child_exit = process.exitcode
                self.last_child_pid = process.pid
                process.close()
            if pipe is not None:
                pipe.close()
            if child is not None:
                child.close()
            if entered:
                self.admission.leave()
