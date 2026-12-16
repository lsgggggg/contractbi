"""Deterministic authorization barrier for P09; no production control switch."""
from threading import Event

class AuthorizationBarrier:
    def __init__(self): self.entered,self.release=Event(),Event()
    def hold(self):
        self.entered.set()
        if not self.release.wait(5): raise AssertionError('test barrier timeout')
    def wait(self):
        if not self.entered.wait(5): raise AssertionError('test barrier not entered')
