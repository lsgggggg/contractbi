"""Immutable, same-device artifact files. Orphans are retained, never served."""
from dataclasses import dataclass
from pathlib import Path
import os
import secrets
from openbi.domain.hashing import bytes_hash
from .errors import StateError

@dataclass(frozen=True)
class FileIdentity:
    device: int
    inode: int

class MountGuard:
    def __init__(self, root: Path):
        self.root = Path(root).absolute()
        if not self.root.is_dir() or self.root.resolve() != self.root:
            raise StateError('unsafe_data_dir')
        stat = self.root.stat()
        self.identity = FileIdentity(stat.st_dev, stat.st_ino)
    def check(self):
        try:
            stat = self.root.stat()
        except OSError as error:
            raise StateError('unsafe_data_dir') from error
        if self.root.resolve() != self.root or FileIdentity(stat.st_dev, stat.st_ino) != self.identity:
            raise StateError('unsafe_data_dir')
    def inside(self, path: Path):
        self.check()
        path = Path(path).absolute()
        if not path.is_relative_to(self.root) or path.resolve() != path:
            raise StateError('unsafe_data_dir')
        if path.exists() and path.stat().st_dev != self.identity.device:
            raise StateError('unsafe_data_dir')
        return path

class ArtifactStore:
    def __init__(self, directory: Path, guard: MountGuard):
        self.guard = guard
        self.directory = guard.inside(directory)
        self.directory.mkdir(mode=0o700, exist_ok=True)
        stat = self.directory.stat()
        self.identity = FileIdentity(stat.st_dev, stat.st_ino)
    def check(self):
        self.guard.inside(self.directory)
        stat = self.directory.stat()
        if FileIdentity(stat.st_dev, stat.st_ino) != self.identity:
            raise StateError('unsafe_data_dir')
    def prepare(self, data: bytes) -> tuple[str,str]:
        self.check()
        h = bytes_hash(data)
        name = h[7:] + '.json'
        target = self.guard.inside(self.directory / name)
        if target.exists():
            if bytes_hash(target.read_bytes()) != h:
                raise StateError('storage_unavailable')
            return name, h
        staging = self.directory / (secrets.token_hex(16) + '.staging')
        fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd,'wb') as output:
            output.write(data); output.flush(); os.fsync(output.fileno())
        self.check()
        # Writers are serialized by Database; no file can replace an immutable identity.
        os.rename(staging, target)
        self._sync_directory()
        if bytes_hash(target.read_bytes()) != h:
            raise StateError('storage_unavailable')
        return name, h
    def _sync_directory(self):
        fd = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    def read(self, ref: str, expected: str) -> bytes:
        self.check()
        if '/' in ref or '\\' in ref or ref != expected[7:] + '.json':
            raise StateError('storage_unavailable')
        data = self.guard.inside(self.directory / ref).read_bytes()
        if bytes_hash(data) != expected:
            raise StateError('storage_unavailable')
        return data
    def orphans(self, referenced: set[str]) -> list[str]:
        self.check()
        return sorted(p.name for p in self.directory.iterdir() if p.name not in referenced)
