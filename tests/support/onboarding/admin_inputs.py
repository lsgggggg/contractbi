"""Prepare typed IPC input files privately; never submit or auto-confirm them."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sys

PRODUCT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PRODUCT / 'src'))
from openbi.domain.contracts import (
    WorkspaceCreateInput, WorkspaceReceipt, SessionCreateInput, ResourceRegisterInput, ImportInput, ImportReceipt,
    CatalogInspectInput, CatalogInspectReceipt, CatalogApproval,
    CatalogConfirmationReceipt, CatalogPublishInput, PolicyPublishInput, PolicyRelease,
)
from openbi.domain.hashing import bytes_hash, content_hash, canonical_json
from openbi.catalog.metrics import parse_configuration, validate_configuration, CONFIGURATION_SCOPE


def read_model(path, model):
    value = json.loads(path.read_bytes())
    if value.get('kind') == 'ok': value = value['value']
    return model.model_validate_json(canonical_json(value))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=('prepare', 'policy', 'inspect', 'approve', 'publish'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pack', choices=('energy-demo', 'parcel-demo'), default='parcel-demo')
    parser.add_argument('--workspace', default='w_demo')
    parser.add_argument('--policy-base', type=int, default=1)
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--inspection', type=Path)
    parser.add_argument('--configuration', type=Path, help='Exact bound CatalogRelease definition reviewed with the inspection')
    parser.add_argument('--note')
    parser.add_argument('--base', help='Explicit catalog release ID, or literal none for first publish')
    args = parser.parse_args()
    output = args.output.resolve()
    private = Path(os.environ['OPENBI_RUN_DIR']).resolve()
    if not output.is_relative_to(private): parser.error('output must be inside the test run directory')
    output.mkdir(parents=True, exist_ok=False)
    objects = {}
    if args.stage == 'prepare':
        package = PRODUCT / 'samples' / args.pack
        manifest = json.loads((package / 'pack.yaml').read_bytes())
        primary = package / 'data-spec' / ('station_day.csv' if args.pack == 'energy-demo' else 'parcel_receipts.csv')
        objects['01-workspace.json'] = WorkspaceCreateInput(workspace_id=args.workspace,
            label='Synthetic example' if args.pack == 'energy-demo' else 'Private parcel example',
            kind='synthetic_demo' if args.pack == 'energy-demo' else 'private')
        for name, path, kind in (('manifest', package / 'pack.yaml', 'manifest'), ('data', primary, 'csv')):
            objects[f'02-resource-{name}.json'] = ResourceRegisterInput(resource_id='res_' + name,
                workspace_id=args.workspace, kind=kind, absolute_path=str(path.resolve()),
                expected_file_hash=bytes_hash(path.read_bytes()))
        objects['03-import.json'] = ImportInput(resource_ref='res_data', manifest_ref='res_manifest')
        objects['03-catalog-configuration.json'] = parse_configuration((package/'semantic/catalog.json').read_bytes())
        objects['02-resource-catalog.json'] = ResourceRegisterInput(resource_id='res_catalog_configuration',
            workspace_id=args.workspace,kind='manifest',absolute_path=str((package/'semantic/catalog.json').resolve()),
            expected_file_hash=bytes_hash((package/'semantic/catalog.json').read_bytes()))
        objects['02-session.json'] = SessionCreateInput(workspace_id=args.workspace, identity_mode='local_owner')
    elif args.stage == 'policy':
        if args.receipt is None: parser.error('policy requires a successful workspace receipt')
        workspace = read_model(args.receipt, WorkspaceReceipt)
        package = PRODUCT / 'samples' / args.pack
        manifest = json.loads((package / 'pack.yaml').read_bytes())
        expected_kind = 'synthetic_demo' if manifest['policy_template']['synthetic_only'] else 'private'
        if workspace.kind != expected_kind: parser.error('sample policy is incompatible with workspace kind')
        # Identity comes from the verified installation receipt, not a label.
        policy = manifest['policy_template']; policy['workspace_id'] = args.workspace
        policy['workspace_id'] = workspace.workspace_id
        for grant in policy['grants']:
            if grant['actor_id'] == 'owner1': grant['actor_id'] = workspace.owner_actor_id
        policy['version'] = args.policy_base + 1
        policy['object_id'] = 'pol_example_v' + str(policy['version'])
        policy['content_hash'] = content_hash('policy_release', policy)
        objects['07-policy.json'] = PolicyPublishInput(base_policy_version=args.policy_base,
            policy=PolicyRelease.model_validate_json(canonical_json(policy)))
    elif args.stage == 'inspect':
        if args.receipt is None: parser.error('inspect requires a successful import receipt')
        imported = read_model(args.receipt, ImportReceipt)
        objects['04-inspect.json'] = CatalogInspectInput(draft_id=imported.catalog_draft_id)
    elif args.stage == 'approve':
        if args.inspection is None or args.note is None or args.configuration is None:
            parser.error('approve requires inspection, exact bound configuration, and explicit review note')
        inspected = read_model(args.inspection, CatalogInspectReceipt)
        if inspected.diagnostics: parser.error('inspection contains unresolved diagnostics')
        raw=args.configuration.read_bytes()
        configuration=parse_configuration(raw)
        validate_configuration(configuration,inspected.contracts,inspected.draft,configuration.workspace_id)
        digest=bytes_hash(canonical_json(configuration.model_dump(mode='json')))
        if not all(any(e.kind=='definition' and e.scope==CONFIGURATION_SCOPE and e.content_hash==digest
                       for e in c.evidence) for c in inspected.contracts):
            parser.error('configuration differs from immutable inspection evidence')
        objects['05-confirm.json'] = CatalogApproval(draft_id=inspected.draft.draft_id,
            draft_hash=inspected.draft_hash, contract_ids=inspected.draft.contract_ids,
            evidence_ids=sorted({e.evidence_id for c in inspected.contracts for e in c.evidence}),
            decision='confirm', note=args.note)
    else:
        if args.receipt is None or args.base is None: parser.error('publish requires confirmation receipt and explicit base')
        confirmation = read_model(args.receipt, CatalogConfirmationReceipt)
        objects['06-publish.json'] = CatalogPublishInput(draft_id=confirmation.draft_id,
            confirmation_id=confirmation.confirmation_id,
            base_catalog_release_id=None if args.base == 'none' else args.base)
    for name, value in objects.items():
        (output / name).write_bytes(canonical_json(value.model_dump(mode='json')) + b'\n')
    print(json.dumps({'stage': args.stage, 'files': sorted(objects), 'submitted': False}))


if __name__ == '__main__': main()
