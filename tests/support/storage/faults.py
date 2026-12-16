"""Test-only storage faults. Not imported from any production settings path."""
from openbi.storage.errors import StateError

class CommitFault:
    def __init__(self,stage): self.stage,self.triggered=stage,0
    def __call__(self,stage):
        if stage==self.stage:
            self.triggered+=1
            raise StateError('storage_unavailable')
