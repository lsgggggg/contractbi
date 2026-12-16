"""Test-only storage substitute. Not evidence of real storage transaction durability."""
from __future__ import annotations
from dataclasses import dataclass, field
from threading import Lock
from openbi.domain.contracts import (
    AccessContext, PublishReceipt, Ok, CatalogRelease, ConfirmationArtifact,
    ContractRecord, Provenance, CatalogMetric,
)
from openbi.domain.hashing import content_hash, bytes_hash
from openbi.connections.errors import IngestionError, require
from openbi.catalog.metrics import catalog_configuration
from openbi.domain.semantics import validate_domain


@dataclass
class MemoryRepository:
    workspace: str = 'w_demo'
    kind: str = 'synthetic_demo'
    owner: str = 'owner1'
    artifacts: dict = field(default_factory=dict)
    blobs: dict = field(default_factory=dict)
    snapshots: dict = field(default_factory=dict)
    drafts: dict = field(default_factory=dict)
    contract_map: dict = field(default_factory=dict)
    receipts: dict = field(default_factory=dict)
    releases: dict = field(default_factory=dict)
    confirmations: dict = field(default_factory=dict)
    current_policy: object = None
    active: str | None = None
    fail_commit: bool = False
    publish_calls: int = 0
    lock: Lock = field(default_factory=Lock)

    def require_admin(self, context):
        require(context.workspace_id == self.workspace and context.actor_id == self.owner and
                context.identity_mode == 'local_owner', 'trusted admin', 'access_denied')
        require(self.current_policy is not None and context.policy_version == self.current_policy.version,
                'current policy', 'stale_authorization')

    def workspace_kind(self, workspace_id):
        require(workspace_id == self.workspace, 'workspace', 'access_denied')
        return self.kind

    def put_artifact(self, record, content=None):
        key = (record.workspace_id, record.record_type, record.record_id)
        previous = self.artifacts.get(key)
        require(previous is None or previous == record, 'immutable artifact ID', 'idempotency_conflict')
        self.artifacts[key] = record
        if content is not None: self.blobs[(record.workspace_id, record.record_id)] = content

    def resource(self, workspace_id, resource_id):
        key = (workspace_id, 'resource_record', resource_id)
        require(key in self.artifacts, 'resource missing', 'access_denied')
        return self.artifacts[key].payload

    def snapshot(self, workspace_id, snapshot_id):
        require(workspace_id == self.workspace and snapshot_id in self.snapshots, 'snapshot missing', 'stale_source')
        return self.snapshots[snapshot_id]

    def draft(self, workspace_id, draft_id):
        require(workspace_id == self.workspace and draft_id in self.drafts, 'draft missing', 'access_denied')
        return self.drafts[draft_id]

    def contracts(self, workspace_id, contract_ids):
        require(workspace_id == self.workspace and all(id in self.contract_map for id in contract_ids), 'contract missing')
        return [self.contract_map[id] for id in contract_ids]

    def evidence(self, workspace_id, evidence_id):
        key = (workspace_id, 'evidence_record', evidence_id)
        require(key in self.artifacts, 'evidence missing')
        return self.artifacts[key].payload

    def content(self, workspace_id, artifact_id):
        require((workspace_id, artifact_id) in self.blobs, 'evidence bytes missing')
        return self.blobs[(workspace_id, artifact_id)]

    def policy(self, context): self.require_admin(context); return self.current_policy

    def imported(self, workspace_id, pack_id, version, digest):
        key = (workspace_id, pack_id, version)
        if key not in self.receipts: return None
        receipt = self.receipts[key]
        require(receipt.manifest_hash == digest, 'pack version immutable', 'idempotency_conflict')
        return receipt

    def commit_import(self, source, draft, contracts, artifacts, data_path, receipt, pack_id, version, contents):
        with self.lock:
            require(not self.fail_commit, 'injected commit failure', 'storage_unavailable')
            self.snapshots[source.object_id] = source
            self.drafts[draft.draft_id] = draft
            for contract in contracts: self.contract_map[contract.object_id] = contract
            for artifact in artifacts: self.put_artifact(artifact)
            for artifact, data in contents: self.put_artifact(artifact, data)
            self.receipts[(self.workspace, pack_id, version)] = receipt

    def commit_confirmation(self, workspace_id, confirmation_id, record):
        require(workspace_id == self.workspace, 'confirmation workspace', 'access_denied')
        self.confirmations[confirmation_id] = record
        self.put_artifact(ConfirmationArtifact(record_id=confirmation_id, workspace_id=workspace_id,
            record_type='confirmation_record', content_hash=content_hash('confirmation_record', record.model_dump(mode='json')), payload=record))

    def confirmation(self, workspace_id, confirmation_id):
        require(workspace_id == self.workspace and confirmation_id in self.confirmations, 'confirmation missing', 'access_denied')
        return self.confirmations[confirmation_id]

    def publish_catalog(self, draft, approval, context, base_catalog_release_id):
        from openbi.connections.errors import refusal
        with self.lock:
            self.publish_calls += 1
            try:
                self.require_admin(context)
                require(self.active == base_catalog_release_id, 'base CAS', 'version_conflict')
                require(not self.fail_commit, 'injected publish failure', 'storage_unavailable')
                release_id = 'cat_' + str(len(self.releases) + 1)
                configuration = catalog_configuration(draft,
                    self.contracts(context.workspace_id,draft.contract_ids),self,context.workspace_id)
                names = {entry.contract_id: entry for entry in configuration.metrics}
                # Lifecycle projection is explicit; original draft/contract bytes
                # are not overwritten. Real storage integration must bind these IDs.
                effective = []
                for i, id in enumerate(draft.contract_ids):
                    original = self.contract_map[id]
                    updated = original.model_copy(update={'object_id': f'confirmed_{len(self.releases)+1}_{i}',
                        'confirmation': 'confirmed', 'revision': original.revision+1,
                        'provenance': Provenance(origin='derived', producer='manual_confirmation', parents=[id])})
                    effective.append(updated)
                release = CatalogRelease(schema_version='openbi/catalog_release/v1', object_id=release_id,
                    workspace_id=self.workspace, provenance=Provenance(origin='derived', producer='catalog_publish', parents=[]),
                    release_no=len(self.releases)+1, source_snapshot_id=draft.source_snapshot_id,
                    contract_ids=[c.object_id for c in effective], dimensions=draft.dimensions, relations=[], status='published',
                    metrics=[CatalogMetric(metric_id=c.metric_id,contract_id=c.object_id,label=names[id].label)
                             for id,c in zip(draft.contract_ids,effective)],
                    approved_by=context.actor_id, published_at=approval.approved_at, content_hash=draft.content_hash)
                release = release.model_copy(update={'content_hash': content_hash('catalog_release', release.model_dump(mode='json'))})
                validate_domain('CatalogRelease',release.model_dump(mode='json'),
                    {c.object_id:c.model_dump(mode='json') for c in effective})
                for c in effective: self.contract_map[c.object_id] = c
                self.releases[release_id] = release; self.active = release_id
                return Ok(kind='ok', value=PublishReceipt(draft_id=draft.draft_id, catalog_release_id=release_id,
                    source_snapshot_id=draft.source_snapshot_id, policy_version=context.policy_version, active=True))
            except IngestionError as error: return refusal(error)
