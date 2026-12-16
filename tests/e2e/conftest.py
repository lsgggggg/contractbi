import subprocess

import pytest

from tests.support.runtime.browser import ROOT


@pytest.fixture(scope="session", autouse=True)
def built_browser_assets(tmp_path_factory):
    static = tmp_path_factory.mktemp("browser-static")
    subprocess.run(["pnpm", "--dir", "web", "exec", "vite", "build", "--outDir", str(static)],
                   cwd=ROOT, check=True, timeout=120)
    with pytest.MonkeyPatch.context() as env:
        env.setenv("CONTRACTBI_TEST_WEB", str(static))
        yield
