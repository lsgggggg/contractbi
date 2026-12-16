"""Deterministic process barriers; no fault switches in product flows."""
from dataclasses import dataclass
from pathlib import Path
import threading
import time
from openbi.execution.worker import QUERY_STARTUP_BUDGET_MS


@dataclass
class Cancellation:
    cancelled: bool = False
    def is_cancelled(self):
        return self.cancelled


def after_barrier(path, action, *, deadline=QUERY_STARTUP_BUDGET_MS / 1000 + 20, stopped=None):
    errors = []
    def run():
        end = time.monotonic() + deadline
        while not Path(path).exists():
            if stopped is not None and stopped.is_set():
                errors.append('execution ended before barrier'); return
            if time.monotonic() >= end:
                errors.append('barrier not reached'); return
            if stopped is None: threading.Event().wait(0.01)
            else: stopped.wait(0.01)
        try:
            action()
        except Exception as error:
            errors.append(repr(error))
    thread = threading.Thread(target=run)
    thread.start()
    return thread, errors
