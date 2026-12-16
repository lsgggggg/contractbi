"""Test-only faults around a real data worker and native DuckDB close."""
from dataclasses import dataclass
import json
import multiprocessing
import os
from pathlib import Path
import signal
import sys
from threading import Event
import time
from openbi.connections.data_worker import DEFAULT_DATA_TIMEOUT_SECONDS
from openbi.connections.spawn import start_data_process


def stage(path, name, **values):
    with Path(path).open('a') as output:
        output.write(json.dumps({'stage': name, 'at': time.monotonic(), **values}) + '\n')


class ObservedPipe:
    def __init__(self, raw, log): self.raw, self.log = raw, log
    def send(self, value):
        stage(self.log, 'reply', status=value[0])
        self.raw.send(value)
    def close(self): self.raw.close()


class ClosingConnection:
    def __init__(self, raw, fault): self.raw, self.fault = raw, fault
    def __getattr__(self, name): return getattr(self.raw, name)
    def close(self):
        stage(self.fault.log, 'close_started')
        # Controlled test lag; the product always awaits real process exit.
        if self.fault.close_seconds: Event().wait(self.fault.close_seconds)
        self.raw.close()
        stage(self.fault.log, 'close_completed')
        if self.fault.close_error:
            stage(self.fault.log, 'close_failed')
            raise RuntimeError('test-only native close failure')


def observed_worker(pipe, mode, path, tables, limits, fault, ready):
    stage(fault.log, 'worker_started', pid=os.getpid())
    if ready is not None:
        # Expose actual interpreter readiness before data work. An expired
        # startup budget must reject without waiting for a database reply.
        ready.set()
        Event().wait(DEFAULT_DATA_TIMEOUT_SECONDS)
        return
    if fault.early_exit:
        pipe.close(); os._exit(12)
    if fault.ignore_term:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    import duckdb
    original = duckdb.connect
    duckdb.connect = lambda *args, **kwargs: ClosingConnection(original(*args, **kwargs), fault)
    from openbi.connections.data_worker import worker as _worker
    _worker(ObservedPipe(pipe, fault.log), mode, path, tables, limits)
    stage(fault.log, 'worker_returned', modules=sorted(sys.modules), main_file=getattr(sys.modules.get('__main__'), '__file__', None))
    if fault.exit_code is not None: os._exit(fault.exit_code)
    if fault.exit_seconds:
        stage(fault.log, 'exit_pending')
        Event().wait(fault.exit_seconds)


@dataclass
class Fault:
    log: str
    close_seconds: float = 0
    close_error: bool = False
    exit_seconds: float = 0
    exit_code: int | None = None
    early_exit: bool = False
    ignore_term: bool = False
    observe_ready_before_start_returns: bool = False


class ObservedProcess:
    def __init__(self, raw, context): self.raw, self.context = raw, context
    def __getattr__(self, name): return getattr(self.raw, name)
    def start(self):
        started = time.monotonic()
        start_data_process(self.raw)
        self.context.pids.append(self.raw.pid)
        if self.context.fault.observe_ready_before_start_returns:
            assert self.context.ready.wait(DEFAULT_DATA_TIMEOUT_SECONDS), 'real child did not reach its startup event'
        self.context.startup_elapsed = time.monotonic() - started
    def join(self, timeout=None):
        self.raw.join(timeout)
        self.context.joins.append({'timeout': timeout, 'alive': self.raw.is_alive(), 'exitcode': self.raw.exitcode})
    def close(self):
        self.context.exits.append(self.raw.exitcode)
        self.raw.close()


class ObservedContext:
    """Observe genuine spawn processes; all pipes and joins remain native."""
    def __init__(self, fault):
        self.raw = multiprocessing.get_context('spawn')
        self.fault = fault
        self.pids, self.joins, self.exits = [], [], []
        self.polls = []
        self.ready = self.raw.Event() if fault.observe_ready_before_start_returns else None
    def Pipe(self, **options):
        receiving, sending = self.raw.Pipe(**options)
        return ReceivingPipe(receiving, self), sending
    def Process(self, *, target, args):
        return ObservedProcess(self.raw.Process(target=observed_worker, args=(*args, self.fault, self.ready)), self)


class ReceivingPipe:
    def __init__(self, raw, context): self.raw, self.context = raw, context
    def __getattr__(self, name): return getattr(self.raw, name)
    def poll(self, timeout):
        self.context.polls.append(timeout)
        return self.raw.poll(timeout)


def read_stages(log):
    path = Path(log)
    return [] if not path.exists() else [json.loads(line) for line in path.read_text().splitlines()]
