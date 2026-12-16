"""A shared authorization barrier and BEGIN IMMEDIATE serialize read/write snapshots."""
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from threading import RLock, Lock
from typing import Protocol
from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool
from .artifact_store import MountGuard, ArtifactStore, FileIdentity
from .errors import StateError

class FaultHook(Protocol):
    def __call__(self, stage: str) -> None: ...

_LOCKS: dict[str,RLock] = {}
_REGISTRY_LOCK = Lock()

def shared_lock(path):
    with _REGISTRY_LOCK:
        return _LOCKS.setdefault(str(path), RLock())

class Database:
    def __init__(self, data_dir: Path, *, allowed_root: Path, fault: FaultHook | None = None):
        self.guard = MountGuard(allowed_root)
        self.data_dir = self.guard.inside(data_dir)
        self.data_dir.mkdir(mode=0o700, exist_ok=True)
        self.guard.inside(self.data_dir)
        self.path = self.data_dir / 'state.sqlite3'
        self.guard.inside(self.path)
        self.lock = shared_lock(self.path)
        self.fault = fault
        self.path_identity=None
        self.store = ArtifactStore(self.data_dir / 'artifacts', self.guard)
        self.engine = create_engine('sqlite+pysqlite:///' + str(self.path), poolclass=NullPool,
                                    connect_args={'timeout': 5, 'check_same_thread': False})
        @event.listens_for(self.engine, 'connect')
        def configure(connection, record):
            connection.isolation_level = None
            connection.execute('PRAGMA foreign_keys=ON')
            mode = connection.execute('PRAGMA journal_mode=DELETE').fetchone()[0]
            connection.execute('PRAGMA synchronous=FULL')
            connection.execute('PRAGMA busy_timeout=5000')
            if mode != 'delete':
                raise StateError('init_failed')
        try:
            with self.transaction() as c:
                import_module('openbi.storage.migrations.001_initial').upgrade(c)
                if c.exec_driver_sql('PRAGMA quick_check').scalar_one() != 'ok':
                    raise StateError('init_failed')
            stat=self.path.stat()
            self.path_identity=FileIdentity(stat.st_dev,stat.st_ino)
        except Exception:
            self.engine.dispose()
            raise
    def check(self):
        self.guard.inside(self.data_dir)
        self.guard.inside(self.path)
        self.store.check()
        if self.path_identity is not None:
            if not self.path.is_file():raise StateError('storage_unavailable')
            stat=self.path.stat()
            if FileIdentity(stat.st_dev,stat.st_ino)!=self.path_identity:raise StateError('unsafe_data_dir')
    @contextmanager
    def transaction(self, *, write=True):
        with self.lock:
            self.check()
            with self.engine.connect() as c:
                c.exec_driver_sql('BEGIN IMMEDIATE' if write else 'BEGIN')
                try:
                    yield c
                    self.check()
                    if write and self.fault:
                        self.fault('before_commit')
                    c.commit()
                except BaseException:
                    c.rollback()
                    raise
                if write and self.fault:
                    self.fault('after_commit')
    def receipt(self):
        with self.transaction(write=False) as c:
            return {'schema_version':c.exec_driver_sql('PRAGMA user_version').scalar_one(),
                    'sqlite_version':c.exec_driver_sql('SELECT sqlite_version()').scalar_one(),
                    'journal_mode':c.exec_driver_sql('PRAGMA journal_mode').scalar_one(),
                    'synchronous':c.exec_driver_sql('PRAGMA synchronous').scalar_one(),
                    'foreign_keys':c.exec_driver_sql('PRAGMA foreign_keys').scalar_one(),
                    'compile_options':list(c.exec_driver_sql('PRAGMA compile_options').scalars())}
    def close(self):
        self.engine.dispose()

class UnitOfWork:
    """Composition entry: downstream code never opens a second database writer."""
    def __init__(self, database, authorizer):
        self.database, self.authorizer = database, authorizer
    @contextmanager
    def atomic(self):
        """Use only transaction-bound methods inside; catch failures outside this scope."""
        from .atomic import AtomicCommit
        with self.database.transaction() as c:
            transaction=AtomicCommit(self.database,self.authorizer,c)
            try:
                yield transaction
                transaction._complete()
            finally:
                transaction._close()
    def commit_answer(self, plan, results, facts, acl, job_terminal):
        from openbi.workspace.versions import VersionService
        return VersionService(self.database, self.authorizer).commit_answer(plan, results, facts, acl, job_terminal)
    def publish_catalog(self, draft, approval, context, base_catalog_release_id):
        from openbi.workspace.admin import CatalogPublisher
        return CatalogPublisher(self.database, self.authorizer).publish_catalog(
            draft, approval, context, base_catalog_release_id)
