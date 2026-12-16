"""Bounded query admission and typed-JSON byte accounting, including probes."""
from threading import BoundedSemaphore
from openbi.domain.hashing import canonical_json
from openbi.storage.errors import StateError


class Admission:
    def __init__(self, concurrency, queue_capacity):
        self.slots = BoundedSemaphore(concurrency)
        self.waiters = BoundedSemaphore(concurrency + queue_capacity)

    def enter(self, timeout):
        if not self.waiters.acquire(blocking=False):
            raise StateError('resource_limit')
        if not self.slots.acquire(timeout=timeout):
            self.waiters.release()
            raise StateError('resource_limit')

    def leave(self):
        self.slots.release()
        self.waiters.release()


def byte_size(value):
    return len(canonical_json(value))
