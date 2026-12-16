"""Test-only wrapper around real DuckDB execute; append-only observation windows."""
from dataclasses import dataclass
import json
import os
import sys
from pathlib import Path
import time


@dataclass
class DriverSpy:
    log: str
    nonce: str
    case_id: str = 'unassigned'
    query_id: str = 'unassigned'
    barrier: str | None = None
    release: str | None = None
    lifecycle: str | None = None
    close_delay_seconds: float = 0
    startup_delay_seconds: float = 0
    startup_barrier: str | None = None
    startup_release: str | None = None
    close_exit_code: int | None = None

    def __call__(self, path, configuration):
        self.stage('driver_import_begin')
        import duckdb
        self.stage('driver_import_complete')
        if self.lifecycle:
            with Path(self.lifecycle).open('a') as output:
                output.write(json.dumps({'stage': 'query_imports', 'pid': os.getpid(),
                    'monotonic': time.monotonic(), 'modules': sorted(sys.modules),
                    'main_file': getattr(sys.modules.get('__main__'), '__file__', None)}) + '\n')
        if self.startup_delay_seconds:
            from threading import Event
            Event().wait(self.startup_delay_seconds)
        if self.startup_barrier:
            Path(self.startup_barrier).write_text('before-native-connect\n')
            while self.startup_release is None or not Path(self.startup_release).exists():
                time.sleep(0.01)
        raw = duckdb.connect(path, read_only=True, config=configuration)
        self.stage('driver_connected')
        return ObservedDriver(raw, self)

    def stage(self, name):
        if self.lifecycle:
            with Path(self.lifecycle).open('a') as output:
                output.write(json.dumps({'stage': name, 'pid': os.getpid(),
                    'monotonic': time.monotonic()}) + '\n')


class ObservedDriver:
    def __init__(self, raw, spy):
        self.raw, self.spy = raw, spy

    def execute(self, sql, parameters=None):
        control = sql.startswith('SELECT current_setting') or sql.startswith('SET ')
        if not control and self.spy.barrier:
            Path(self.spy.barrier).write_text('driver-ready\n')
            while self.spy.release is None or not Path(self.spy.release).exists():
                time.sleep(0.01)
        rows = read_log(self.spy.log)
        event = {'case_id': self.spy.case_id, 'query_id': self.spy.query_id, 'nonce': self.spy.nonce, 'sequence': len(rows) + 1, 'pid': os.getpid(),
                 'kind': 'control' if control else 'analysis', 'sql': sql,
                 'parameter_count': len(parameters or []), 'time_ns': time.time_ns()}
        with Path(self.spy.log).open('a') as output:
            output.write(json.dumps(event) + '\n'); output.flush()
        return self.raw.execute(sql, parameters or [])

    def close(self):
        self.raw.close()
        self.spy.stage('connection_closed_after_eof')
        if self.spy.close_delay_seconds:
            # Controlled teardown lag, exceeding the former one-second reap.
            # Query completion is still observed by the real process sentinel.
            from threading import Event
            Event().wait(self.spy.close_delay_seconds)
        self.spy.stage('driver_close_complete')
        if self.spy.close_exit_code is not None:
            os._exit(self.spy.close_exit_code)


def read_log(path):
    file = Path(path)
    return [] if not file.exists() else [json.loads(line) for line in file.read_text().splitlines()]


def analysis_calls(path):
    return [r for r in read_log(path) if r['kind'] == 'analysis']
