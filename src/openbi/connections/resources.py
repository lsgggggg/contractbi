"""Registered local files. No URL, implicit root, symlink or public path."""
from __future__ import annotations
from datetime import datetime, timezone
import os
from pathlib import Path
import stat
from openbi.domain.contracts import (
    AccessContext, PublicResource, ResourceRegisterInput, ResourceRecord,
    ResourceArtifact, Ok, ServiceResult,
)
from openbi.domain.hashing import bytes_hash, content_hash
from openbi.config.settings import RuntimeSettings, SettingsError
from .errors import IngestionError, require, refusal
from .ports import IngestionRepository


def instant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


class ResourceFiles:
    def __init__(self, settings: RuntimeSettings):
        data_root = Path(settings.data_dir)
        require(data_root.is_absolute() and data_root.is_dir() and data_root.resolve() == data_root,
                'data root must exist and be canonical', 'unsafe_data_dir')
        self._no_links(data_root)
        roots = tuple(Path(root) for root in settings.allowed_resource_roots)
        device_id = data_root.stat().st_dev
        require(bool(roots), 'explicit resource roots required', 'unsafe_data_dir')
        self.settings = settings
        self.roots, self.device_id, self.max_bytes = roots, device_id, settings.import_limits.bytes
        self.identities = {}
        for root in roots:
            require(root.is_absolute() and root.is_dir(), 'root must exist', 'unsafe_data_dir')
            self._no_links(root)
            require(root.stat().st_dev == device_id, 'root device', 'unsafe_data_dir')
            self.identities[root] = (root.stat().st_dev, root.stat().st_ino)

    @staticmethod
    def _no_links(path: Path) -> None:
        for component in (path, *path.parents):
            require(not component.is_symlink(), 'symlink refused', 'import_rejected')

    def read(self, path: Path, record: ResourceRecord | None = None) -> tuple[bytes, os.stat_result]:
        require(path.is_absolute() and '..' not in path.parts, 'absolute canonical resource', 'import_rejected')
        try:
            authorized = self.settings.authorize_resource(path)
        except SettingsError as error:
            raise IngestionError('access_denied', 'resource outside configured roots') from error
        require(Path(authorized) == path, 'resource must be canonical', 'import_rejected')
        self._no_links(path)
        require(any(path.is_relative_to(root) for root in self.roots), 'resource outside roots', 'access_denied')
        try:
            root = next(root for root in self.roots if path.is_relative_to(root))
            directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                root_stat = os.fstat(directory)
                require((root_stat.st_dev, root_stat.st_ino) == self.identities[root], 'root replaced', 'stale_source')
                relative = path.relative_to(root)
                require(bool(relative.parts), 'file resource required', 'import_rejected')
                for component in relative.parts[:-1]:
                    child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                    os.close(directory)
                    directory = child
                descriptor = os.open(relative.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            finally:
                os.close(directory)
            with os.fdopen(descriptor, 'rb') as stream:
                before = os.fstat(stream.fileno())
                require(stat.S_ISREG(before.st_mode), 'resource is not regular', 'import_rejected')
                require(before.st_dev == self.device_id, 'resource device changed', 'stale_source')
                require(before.st_size <= self.max_bytes, 'byte limit', 'import_rejected')
                if record is not None:
                    require(str(before.st_dev) == record.device_id and str(before.st_ino) == record.file_id,
                            'registered file replaced', 'stale_source')
                data = stream.read(self.max_bytes + 1)
                after = os.fstat(stream.fileno())
                require(len(data) <= self.max_bytes, 'byte limit', 'import_rejected')
                require((before.st_size, before.st_mtime_ns, before.st_ino) ==
                        (after.st_size, after.st_mtime_ns, after.st_ino), 'file changed while reading', 'stale_source')
            self._no_links(path)
            live = path.stat()
            require((live.st_dev, live.st_ino, live.st_mtime_ns) ==
                    (after.st_dev, after.st_ino, after.st_mtime_ns), 'path replaced', 'stale_source')
            if record is not None:
                require(bytes_hash(data) == record.content_hash, 'registered hash changed', 'stale_source')
            return data, after
        except OSError as error:
            raise IngestionError('source_unavailable', 'resource unavailable') from error


class ResourceService:
    def __init__(self, files: ResourceFiles, repository: IngestionRepository):
        self.files, self.repository = files, repository

    def register_resource(self, request: ResourceRegisterInput,
                          context: AccessContext) -> ServiceResult[PublicResource]:
        try:
            self.repository.require_admin(context)
            require(request.workspace_id == context.workspace_id, 'workspace binding', 'access_denied')
            require(context.identity_mode == 'local_owner', 'admin identity', 'access_denied')
            data, info = self.files.read(Path(request.absolute_path))
            require(bytes_hash(data) == request.expected_file_hash, 'resource hash mismatch', 'import_rejected')
            record = ResourceRecord(resource_id=request.resource_id, workspace_id=request.workspace_id,
                kind=request.kind, canonical_path=str(Path(request.absolute_path)), device_id=str(info.st_dev),
                file_id=str(info.st_ino), content_hash=bytes_hash(data), registered_by=context.actor_id,
                registered_at=instant(), read_only=True)
            mapping = record.model_dump(mode='json')
            artifact = ResourceArtifact(record_id=record.resource_id, workspace_id=record.workspace_id,
                record_type='resource_record', content_hash=content_hash('resource_record', mapping), payload=record)
            self.repository.put_artifact(artifact)
            return Ok(kind='ok', value=PublicResource(resource_id=record.resource_id,
                workspace_id=record.workspace_id, kind=record.kind, content_hash=record.content_hash))
        except IngestionError as error:
            return refusal(error)
