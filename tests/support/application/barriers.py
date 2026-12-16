"""Short deterministic barriers; never imported by production code."""
from threading import Event


class Barrier:
    def __init__(self):
        self.entered, self.released = Event(), Event()

    def hold(self):
        self.entered.set()
        assert self.released.wait(30), 'barrier release timed out'

    def wait(self):
        assert self.entered.wait(30), 'barrier was not reached'

    def release(self):
        self.released.set()
