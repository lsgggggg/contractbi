"""Cancellation is persisted before observers are signalled; publication uses storage CAS."""
from threading import Event
from openbi.domain.state_machine import TERMINAL_STATES
from openbi.storage import Jobs


class Cancelled(Exception):
    pass


class JobCancellation:
    def __init__(self, database, workspace_id: str, job_id: str):
        self.database = database
        self.workspace_id, self.job_id = workspace_id, job_id
        self._signal = Event()

    def signal(self) -> None:
        self._signal.set()

    def is_cancelled(self) -> bool:
        if self._signal.is_set():
            return True
        with self.database.transaction(write=False) as connection:
            state = Jobs(self.database, connection).get(self.workspace_id, self.job_id).state
        return state in TERMINAL_STATES

    def check(self) -> None:
        if self.is_cancelled():
            raise Cancelled()
