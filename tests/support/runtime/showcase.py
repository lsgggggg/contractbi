"""Run the native demo CLI against a short-lived private state directory."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]


@contextmanager
def native_state():
    with TemporaryDirectory(prefix='cbi-demo-', dir=Path('/tmp').resolve()) as directory:
        yield Path(directory)


class DemoProcess:
    def __init__(self, data):
        self.data = data
        with socket.socket() as port:
            port.bind(('127.0.0.1', 0))
            self.port = port.getsockname()[1]
        self.env = {**os.environ, 'PYTHONPATH': str(ROOT / 'src')}
        self.pid = None

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, '-m', 'openbi.runtime.cli', *args, '--json'],
                                env=self.env, cwd=self.data, capture_output=True, text=True, timeout=150)
        parsed = json.loads(result.stdout)
        if ok:
            log = self.data / 'server.log'
            assert result.returncode == 0 and parsed['ok'], (args[:2], parsed, log.read_text() if log.is_file() else result.stderr)
        else:
            assert result.returncode != 0 and not parsed['ok'], result
        return parsed

    def start(self):
        result = self.cli('demo', '--detach', '--no-browser', '--port', str(self.port),
                          '--data-dir', str(self.data))
        assert 'bootstrap_file_ref' not in result['data']
        self.pid = result['data']['pid']
        return result['data']['url']

    def stop(self):
        if self.pid:
            self.cli('stop', '--data-dir', str(self.data))
            self.pid = None
