"""Test launcher for the real app and an independently built frontend."""
import os
from functools import partial
from pathlib import Path
from time import monotonic, sleep

from openbi.runtime import server, web_assets


if __name__ == "__main__":
    if marker := os.environ.get("CONTRACTBI_TEST_HOLD_QUERY"):
        from openbi.execution.runner import QueryExecutor

        execute = QueryExecutor.execute
        hold = Path(marker)

        def wait_for_browser_reconnection(self, *args, **kwargs):
            deadline = monotonic() + 45
            while hold.is_file() and monotonic() < deadline:
                sleep(.02)
            if hold.is_file():
                raise TimeoutError("The browser did not release the query fixture")
            return execute(self, *args, **kwargs)

        QueryExecutor.execute = wait_for_browser_reconnection
    web_assets.mount_static = partial(web_assets.mount_static, root=os.environ["CONTRACTBI_TEST_WEB"])
    server.main()
