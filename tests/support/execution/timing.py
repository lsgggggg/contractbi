"""Owned test observations of real spawn, cancellation and bounded threads."""
from contextlib import contextmanager
from dataclasses import dataclass
import multiprocessing
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from threading import Event, Thread
from time import monotonic
from unittest.mock import patch
from openbi.execution.spawn import start_query_process
from openbi.execution.worker import QUERY_STARTUP_BUDGET_MS

POSITIVE_QUERY_TIMEOUT_MS = 60000
CLOSE_STARTUP_SECONDS = QUERY_STARTUP_BUDGET_MS / 1000
CLOSE_CANCELLATION_OBSERVATION_SECONDS = CLOSE_STARTUP_SECONDS + 10 + 3


@contextmanager
def on_spawn(action):
    """Run an action after real start returns, before the parent's receive loop."""
    original = BaseProcess.start
    observed = []
    def start(process):
        original(process)
        observed.append({'pid': process.pid, 'spawn_returned': monotonic()})
        action()
        observed[-1]['action_completed'] = monotonic()
    with patch.object(BaseProcess, 'start', start):
        yield observed


@dataclass
class _ReadyDriver:
    factory: object
    ready: object
    release: object
    closed: object
    close_release: object
    startup_timeout: float
    query_seconds: float

    def __call__(self, path, configuration):
        driver = self.factory(path, configuration)
        self.ready.release()
        if not self.release.acquire(timeout=self.startup_timeout):
            driver.close()
            raise TimeoutError('prepared worker was not released')
        return _ClosingConnection(driver, self.closed, self.close_release, self.query_seconds)


@dataclass
class _ClosingConnection:
    driver: object
    closed: object
    release: object
    timeout: float

    def __getattr__(self, name):
        return getattr(self.driver, name)

    def close(self):
        self.driver.close()
        self.closed.release()
        # Keep the real worker in teardown until the parent observes EOF/close.
        # Cancellation still terminates it through the unchanged executor.
        self.release.acquire(timeout=self.timeout)


class _PreparedProcess:
    def __init__(self, process, release, closed, close_release, preparation, query_seconds):
        self.process, self.release, self.closed = process, release, closed
        self.native_close = process.close
        self.close_release, self.preparation = close_release, preparation
        # Conservative bound: set BEFORE returning Process to the executor,
        # which subsequently establishes its own unchanged query deadline.
        self.deadline = monotonic() + query_seconds
        self.released, self.is_closed = False, False

    def __getattr__(self, name):
        return getattr(self.process, name)

    def start(self):
        assert not self.released, 'prepared worker must be released only once'
        self.preparation['query_released'] = monotonic()
        self.released = True
        self.release.release()

    def close(self):
        self.native_close()
        self.is_closed = True

    def cleanup(self):
        # Never notify a waiter after terminating it: Event.notify_all can
        # await an acknowledgement from the dead process. One-shot semaphore
        # signals do not require acknowledgements; cleanup only reaps.
        if not self.is_closed:
            if self.process.is_alive():
                self.process.terminate(); self.process.join(timeout=1)
            if self.process.is_alive():
                self.process.kill(); self.process.join(timeout=1)
            self.close()


@contextmanager
def on_reap(action, *, prepare_startup=False, startup_timeout=CLOSE_STARTUP_SECONDS, query_seconds=10):
    """Cancel only on a real EOF, after native close when startup is prepared.

    Preparation applies only to this test's same real query worker: spawn,
    imports and native connect precede the fault window; no SQL runs until the
    executor calls start and establishes its original ten-second deadline.
    Missing EOF or an expired deadline cannot trigger cancellation in cleanup.
    """
    original_recv, original_context = Connection.recv, multiprocessing.get_context
    observed, prepared, receivers = [], [], []
    context = original_context('spawn')

    class PreparedContext:
        def Pipe(self, *args, **kwargs):
            pair = context.Pipe(*args, **kwargs)
            receivers.append(pair[0])
            return pair

        def Process(self, *, target, args):
            from openbi.execution.worker import worker
            assert target is worker, 'prepare only the real query worker'
            ready, release = context.Semaphore(0), context.Semaphore(0)
            closed, close_release = context.Semaphore(0), context.Semaphore(0)
            arguments = (*args[:-1], _ReadyDriver(args[-1], ready, release, closed,
                                                  close_release, startup_timeout, query_seconds))
            process = context.Process(target=target, args=arguments)
            preparation = {'started': monotonic(), 'sql_gated_until_query_start': True}
            try:
                start_query_process(process)
                preparation['pid'] = process.pid
                assert ready.acquire(timeout=startup_timeout), 'real worker cold-start prerequisite not ready'
                assert process.is_alive(), 'prepared real worker exited before query start'
                preparation['native_connection_ready'] = monotonic()
            except BaseException:
                if process.pid is not None:
                    if process.is_alive(): process.terminate(); process.join(timeout=1)
                    if process.is_alive(): process.kill(); process.join(timeout=1)
                    process.close()
                raise
            item = _PreparedProcess(process, release, closed, close_release, preparation, query_seconds)
            prepared.append(item)
            # Return this same real SpawnProcess to the product helper. Only
            # these test-owned callbacks release/observe the prepared worker.
            process.start, process.close = item.start, item.close
            return process

    def get_context(method=None):
        return PreparedContext() if prepare_startup and method == 'spawn' else original_context(method)

    def recv(connection):
        message = original_recv(connection)
        if (not observed and (not prepare_startup or any(connection is item for item in receivers))
                and isinstance(message, tuple) and len(message) == 2 and message[0] == 'eof'):
            event = {'eof_received': monotonic(), 'cancel_issued': False}
            observed.append(event)
            if prepare_startup:
                item, = prepared
                event['preparation'] = dict(item.preparation)
                remaining = max(0, item.deadline - monotonic())
                if not item.closed.acquire(timeout=remaining):
                    return message
                event['native_close_observed'] = monotonic()
                event['pid'] = item.pid
                event['worker_alive_at_close'] = item.is_alive()
                if monotonic() >= item.deadline:
                    return message
            action()
            event.update(cancel_issued=True, action_completed=monotonic())
        return message

    try:
        with patch.object(multiprocessing, 'get_context', get_context), patch.object(Connection, 'recv', recv):
            yield observed
    finally:
        for item in prepared:
            item.cleanup()


def execute_thread(action, *, timeout, on_timeout=None):
    """Wait on completion, join and propagate real executor errors; no sleep."""
    done, value, errors = Event(), [], []
    def run():
        try: value.append(action())
        except BaseException as error: errors.append(error)
        finally: done.set()
    thread = Thread(target=run)
    started = monotonic(); thread.start()
    completed = done.wait(timeout)
    if not completed and on_timeout is not None:
        on_timeout()
        done.wait(3)
    thread.join(timeout=1)
    assert not thread.is_alive(), 'real execution thread was not joined'
    assert completed, 'real execution thread did not finish by its bounded deadline'
    if errors: raise errors[0]
    return value[0], {'execution_thread_joined': True, 'elapsed_seconds': monotonic() - started}
