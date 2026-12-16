"""Import to a fresh candidate, commit an immutable graph, never publish here."""
from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import tempfile
import time
from pydantic import ValidationError
from openbi.domain.semantics import ContractViolation
from openbi.domain.contracts import (
    AccessContext, ImportInput, ImportReceipt, ImportLimits, PhysicalTable,
    PhysicalColumn, ConnectionSpec, ConnectionRecord, ConnectionArtifact,
    ContractRecord, CatalogDraft, EvidenceRef, EvidenceRecord, EvidenceArtifact,
    ContentArtifact, ContentArtifactRecord, DraftArtifact, ArtifactRecord, Ok,
    Provenance, ServiceResult, CatalogRelease, CatalogMetric,
)
from openbi.domain.hashing import bytes_hash, canonical_json, content_hash
from openbi.connections.csv_import import parse_csv, TableData
from openbi.connections.duckdb_source import controlled_database, scan_database, DEFAULT_DATA_TIMEOUT_SECONDS
from openbi.connections.errors import IngestionError, require, refusal
from openbi.connections.ports import IngestionRepository
from openbi.connections.resources import ResourceFiles, instant
from openbi.connections.snapshot import snapshot
from openbi.samplepacks.loader import load_pack
from openbi.catalog.metrics import parse_configuration, validate_configuration, CONFIGURATION_SCOPE


class ImportService:
    def __init__(self, repository: IngestionRepository, resources: ResourceFiles,
                 catalog_configuration: CatalogRelease | None = None):
        analysis_root = Path(resources.settings.data_dir)
        limits = resources.settings.import_limits
        require(analysis_root.is_absolute() and analysis_root.is_dir() and analysis_root.resolve() == analysis_root,
                'analysis root', 'unsafe_data_dir')
        require(analysis_root.stat().st_dev == resources.device_id, 'analysis device', 'unsafe_data_dir')
        self.repository, self.resources, self.analysis_root, self.limits = repository, resources, analysis_root, limits
        self.configuration = catalog_configuration

    def import_data(self, request: ImportInput, context: AccessContext) -> ServiceResult[ImportReceipt]:
        try:
            deadline = time.monotonic() + DEFAULT_DATA_TIMEOUT_SECONDS
            def remaining():
                seconds = deadline - time.monotonic()
                require(seconds > 0, 'controlled import timeout', 'import_rejected')
                return seconds
            self.repository.require_admin(context)
            require(context.identity_mode == 'local_owner', 'trusted importer', 'access_denied')
            resource = self.repository.resource(context.workspace_id, request.resource_ref)
            manifest_resource = self.repository.resource(context.workspace_id, request.manifest_ref)
            require(resource.workspace_id == manifest_resource.workspace_id == context.workspace_id and
                    manifest_resource.kind == 'manifest' and resource.kind in ('csv', 'duckdb'),
                    'resource binding', 'access_denied')
            manifest_bytes, _ = self.resources.read(Path(manifest_resource.canonical_path), manifest_resource)
            data_bytes, _ = self.resources.read(Path(resource.canonical_path), resource)
            manifest, files, digest = load_pack(manifest_bytes, Path(manifest_resource.canonical_path).parent, self.resources)
            configuration = None
            if self.configuration is not None:
                configuration = parse_configuration(canonical_json(self.configuration.model_dump(mode='json')))
                template_draft = CatalogDraft(draft_id='draft_configuration',
                    source_snapshot_id=configuration.source_snapshot_id,
                    contract_ids=[c.object_id for c in manifest.contracts], dimensions=manifest.dimensions,
                    content_hash=digest, state='draft')
                validate_configuration(configuration, manifest.contracts, template_draft, configuration.workspace_id)
            # A label change creates a different immutable graph, even though
            # the unchanged data manifest still has the same pack hash.
            graph_hash = digest if configuration is None else bytes_hash(canonical_json(
                [digest, configuration.model_dump(mode='json')]))
            token = graph_hash[7:31]
            origin = 'synthetic' if self.repository.workspace_kind(context.workspace_id) == 'synthetic_demo' else 'user'
            provenance = Provenance(origin=origin, producer='controlled_import', parents=[])
            table_ids = {c.table_id for c in manifest.columns}
            require(table_ids == {p.table_id for p in manifest.primary_keys} == {f.table_id for f in manifest.files}, 'manifest tables')
            require(sum(len(content) for _, content in files) <= self.limits.bytes, 'total bytes', 'import_rejected')
            connection = ConnectionSpec(schema_version='openbi/connection_spec/v1', object_id='conn_' + token,
                workspace_id=context.workspace_id, provenance=provenance, kind='csv_import' if resource.kind == 'csv' else 'duckdb',
                location_ref=resource.resource_id, scope=[{'table_id': tid, 'column_ids': [c.column_id for c in manifest.columns if c.table_id == tid]}
                for tid in sorted(table_ids)], read_only=True, sample_limit=0, egress='none')
            mappings = []
            for tid in sorted(table_ids):
                declaration = next(f for f in manifest.files if f.table_id == tid)
                # File stems are explicit physical mappings, never business constants.
                mappings.append(PhysicalTable(table_id=tid, physical_schema='main', physical_name=Path(declaration.relative_path).stem,
                    columns=[PhysicalColumn(column_id=c.column_id, physical_name=c.physical_name,
                    logical_type=c.logical_type, nullable=c.nullable) for c in manifest.columns if c.table_id == tid],
                    primary_key=next(k.column_ids for k in manifest.primary_keys if k.table_id == tid), row_count=None, uniqueness='unknown'))
            candidate = None
            if resource.kind == 'csv':
                require(any(Path(resource.canonical_path) == Path(manifest_resource.canonical_path).parent / relative
                            and data_bytes == content for relative, content in files), 'registered CSV membership', 'import_rejected')
                tables = tuple(parse_csv(next(content for relative, content in files if
                    next(f for f in manifest.files if f.table_id == table.table_id).relative_path == relative),
                    table, connection, self.limits,
                    tuple((c.column_id, c.unit) for c in manifest.columns if c.table_id == table.table_id)) for table in mappings)
            else:
                # Scan the already verified bytes, never a mutable external path.
                candidate = Path(tempfile.mkdtemp(prefix='import-', dir=self.analysis_root))
                frozen_source = candidate / 'registered-source.duckdb'
                with frozen_source.open('xb') as stream: stream.write(data_bytes)
                tables = tuple(replace(table, units=tuple((c.column_id, c.unit) for c in manifest.columns
                               if c.table_id == table.table.table_id)) for table in
                               scan_database(frozen_source, tuple(mappings), connection, self.limits, remaining()))
            # Recheck registered identity/hash before admitting the candidate.
            self.resources.read(Path(resource.canonical_path), resource)
            self.resources.read(Path(manifest_resource.canonical_path), manifest_resource)
            require(sum(len(t.rows) for t in tables) <= self.limits.rows, 'total rows', 'import_rejected')
            source = snapshot(connection, tables, 'snap_' + token)
            reused = self.repository.imported(context.workspace_id, manifest.pack_id, manifest.pack_version, digest)
            if reused is not None:
                previous = self.repository.snapshot(context.workspace_id, reused.source_snapshot_id)
                require(previous.content_hash == source.content_hash, 'same pack version has changed data', 'import_rejected')
                require(reused.catalog_draft_id == 'draft_' + token,
                        'same pack version has changed configuration', 'idempotency_conflict')
                remaining()
                return Ok(kind='ok', value=reused.model_copy(update={'reused': True}))
            if candidate is None: candidate = Path(tempfile.mkdtemp(prefix='import-', dir=self.analysis_root))
            database = candidate / 'data.duckdb'
            controlled_database('write', database, tables, self.limits, remaining())
            # Template identities and claims are never trusted. Explicit mappings
            # bind fresh server IDs/workspace/evidence; confirmation stays draft.
            observed_units = [row[c.column_id] for t in tables for c in t.table.columns
                if c.logical_type == 'string' and dict(t.units).get(c.column_id) is not None for row in t.rows]
            scan_bytes = canonical_json({'source_hash': source.content_hash, 'observed_unit_values': observed_units,
                'declared_units': [[c.table_id, c.column_id, c.unit] for c in manifest.columns],
                'declared_domains': {d.dimension_id: d.entity_domain for d in manifest.dimensions}})
            evhash = bytes_hash(scan_bytes); ev_id, content_id = 'ev_' + token, 'content_' + token
            observed_at = instant()
            ev = EvidenceRecord(evidence_id=ev_id, kind='full_scan', content_hash=evhash, scope='approved source full scan',
                observed_at=observed_at, content_artifact_id=content_id, visibility='admin')
            reference = EvidenceRef(evidence_id=ev_id, kind='full_scan', content_hash=evhash, scope=ev.scope, observed_at=observed_at)
            contracts = []
            for i, template in enumerate(manifest.contracts):
                value = template.model_dump(mode='json')
                value.update(object_id=f'contract_{token}_{i}', workspace_id=context.workspace_id,
                    provenance=provenance.model_dump(mode='json'), source_snapshot_id=source.object_id,
                    confirmation='draft', evidence=[reference.model_dump(mode='json')])
                contracts.append(ContractRecord.model_validate_json(canonical_json(value)))
            draft = CatalogDraft(draft_id='draft_' + token, source_snapshot_id=source.object_id,
                contract_ids=[c.object_id for c in contracts], dimensions=manifest.dimensions, content_hash=digest, state='draft')
            draft = draft.model_copy(update={'content_hash': content_hash('catalog_draft', draft.model_dump(mode='json'))})
            connection_record = ConnectionRecord(connection=connection, resource_id=resource.resource_id,
                                                content_hash=content_hash('connection_spec', connection.model_dump(mode='json')))
            metadata = ContentArtifact(content_hash=evhash, media_type='application/json')
            artifacts: list[ArtifactRecord] = [
                ConnectionArtifact(record_id=connection.object_id, workspace_id=context.workspace_id, record_type='connection_record',
                    content_hash=content_hash('connection_record', connection_record.model_dump(mode='json')), payload=connection_record),
                EvidenceArtifact(record_id=ev_id, workspace_id=context.workspace_id, record_type='evidence_record',
                    content_hash=content_hash('evidence_record', ev.model_dump(mode='json')), payload=ev),
                ContentArtifactRecord(record_id=content_id, workspace_id=context.workspace_id, record_type='content_artifact',
                    content_hash=content_hash('content_artifact', metadata.model_dump(mode='json')), payload=metadata),
                DraftArtifact(record_id=draft.draft_id, workspace_id=context.workspace_id, record_type='catalog_draft',
                    content_hash=draft.content_hash, payload=draft)]
            contents = [(artifacts[2], scan_bytes)]
            if configuration is not None:
                by_metric = {entry.metric_id: entry for entry in configuration.metrics}
                value = configuration.model_dump(mode='json')
                value.update(object_id='configuration_' + token, workspace_id=context.workspace_id,
                    provenance=provenance.model_dump(mode='json'), source_snapshot_id=source.object_id,
                    contract_ids=draft.contract_ids, metrics=[CatalogMetric(metric_id=c.metric_id,
                        contract_id=c.object_id, label=by_metric[c.metric_id].label).model_dump(mode='json') for c in contracts])
                value['content_hash'] = content_hash('catalog_release', value)
                bound_configuration = parse_configuration(canonical_json(value))
                validate_configuration(bound_configuration, contracts, draft, context.workspace_id)
                configuration_bytes = canonical_json(bound_configuration.model_dump(mode='json'))
                configuration_hash = bytes_hash(configuration_bytes)
                definition_id, definition_content_id = 'definition_' + token, 'definition_content_' + token
                definition = EvidenceRecord(evidence_id=definition_id, kind='definition', content_hash=configuration_hash,
                    scope=CONFIGURATION_SCOPE, observed_at=observed_at, content_artifact_id=definition_content_id, visibility='admin')
                definition_ref = EvidenceRef(evidence_id=definition_id, kind='definition', content_hash=configuration_hash,
                    scope=CONFIGURATION_SCOPE, observed_at=observed_at)
                contracts = [c.model_copy(update={'evidence': [*c.evidence, definition_ref]}) for c in contracts]
                content_metadata = ContentArtifact(content_hash=configuration_hash, media_type='application/json')
                definition_content = ContentArtifactRecord(record_id=definition_content_id, workspace_id=context.workspace_id,
                    record_type='content_artifact', content_hash=content_hash('content_artifact', content_metadata.model_dump(mode='json')),
                    payload=content_metadata)
                artifacts.extend([EvidenceArtifact(record_id=definition_id, workspace_id=context.workspace_id,
                    record_type='evidence_record', content_hash=content_hash('evidence_record', definition.model_dump(mode='json')),
                    payload=definition), definition_content])
                contents.append((definition_content, configuration_bytes))
            receipt = ImportReceipt(source_snapshot_id=source.object_id, catalog_draft_id=draft.draft_id,
                data_revision=source.data_revision, manifest_hash=digest, reused=False)
            # Repository owns the atomic registration; bytes belong to the content
            # artifact and are attached by its adapter, not a second public DTO.
            remaining()
            self.repository.commit_import(source, draft, contracts, artifacts, database, receipt,
                                          manifest.pack_id, manifest.pack_version, tuple(contents))
            return Ok(kind='ok', value=receipt)
        except IngestionError as error: return refusal(error)
        except ContractViolation as error: return refusal(IngestionError(error.code, error.rule))
        except (ValidationError, ValueError) as error: return refusal(IngestionError('invalid_contract', 'import contract validation'))
