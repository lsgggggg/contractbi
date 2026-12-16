"""Run the public demo CLI and drive its actual workbench in Chromium."""
import subprocess
import sys

from tests.support.runtime.browser import run_browser
from tests.support.runtime.showcase import ROOT, DemoProcess, native_state


def test_native_demo_browser(tmp_path):
    subprocess.run(['pnpm', '--dir', 'web', 'build'], cwd=ROOT, check=True, timeout=120)
    with native_state() as data:
        service = DemoProcess(data)
        try:
            url = service.start()
            run_browser('demo', url, tmp_path, 1, CONTRACTBI_DEMO_DB=data / 'state.sqlite3',
                        CONTRACTBI_DEMO_PYTHON=sys.executable)
        finally:
            service.stop()
    assert len(list(tmp_path.rglob('showcase-proof.json'))) == 1
