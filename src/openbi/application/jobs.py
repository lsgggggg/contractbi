"""Persisted snapshots, short storage repository transactions and a bounded serial scheduler."""
from collections.abc import Callable
from queue import Queue, Full
from threading import Thread
from pydantic import BaseModel
from openbi.domain.contracts import JobSnapshot, OutputRefs, BudgetReceipt, TaskEvent
from openbi.storage.repositories import envelope, new_id, now
from openbi.storage.errors import StateError


def evolve(value: BaseModel, **changes):
    return type(value).model_validate({**value.model_dump(mode='json'), **changes})


def empty_outputs() -> OutputRefs:
    return OutputRefs(plan_id=None, result_ids=[], fact_set_id=None, document_id=None,
                      version_id=None, run_binding_id=None)


def created(request_id: str, workspace_id: str, mode: str, output_mode: str) -> JobSnapshot:
    return JobSnapshot(**envelope('job_snapshot', new_id('job'), workspace_id), request_id=request_id,
        state='created', outcome=None, mode=mode, output_mode=output_mode, outputs=empty_outputs(),
        clarification_id=None, error=None, last_seq=0,
        budget=BudgetReceipt(attempts_reserved=0, attempts_used=0, input_tokens=None,
                             output_tokens=None, usage_status='not_called'))


def event_for(snapshot: JobSnapshot, stage: str, *, kind: str = 'state_changed',
              artifact_ref: str | None = None) -> TaskEvent:
    return TaskEvent(**envelope('task_event', new_id('event'), snapshot.workspace_id),
        job_id=snapshot.object_id, request_id=snapshot.request_id, seq=snapshot.last_seq,
        stage=stage, kind=kind, state=snapshot.state, artifact_ref=artifact_ref,
        error=snapshot.error, occurred_at=now())


class Scheduler:
    """No recovery queue. Only newly accepted work is scheduled by this process."""
    def __init__(self, capacity: int):
        self.queue = Queue(maxsize=max(1, capacity))
        self.thread: Thread | None = None
        self.stopped = False

    def start(self) -> None:
        if self.thread is not None:
            return
        self.thread = Thread(target=self._run, name='openbi-requests', daemon=False)
        self.thread.start()

    def enqueue(self, work: Callable[[], None]) -> None:
        if self.stopped:
            raise StateError('not_ready')
        try:
            self.queue.put_nowait(work)
        except Full:
            raise StateError('resource_limit') from None

    def _run(self) -> None:
        while True:
            work = self.queue.get()
            try:
                if work is None:
                    return
                if self.stopped:
                    continue
                work()
            except Exception:
                # A publication/storage failure is recovered as interrupted at the next start.
                # It must not silently kill the serial worker and strand unrelated accepted jobs.
                continue
            finally:
                self.queue.task_done()

    def close(self) -> None:
        self.stopped = True
        if self.thread is not None:
            try:
                self.queue.put(None, timeout=10)
            except Full:
                raise StateError('not_ready') from None
            self.thread.join(timeout=10)
            if self.thread.is_alive():
                raise StateError('not_ready')
