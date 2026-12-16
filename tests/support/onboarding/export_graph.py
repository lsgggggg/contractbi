"""Export actual data versions and DTO fixtures for execution; never an storage PASS."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

PRODUCT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(PRODUCT/'src'))
sys.path.insert(0,str(PRODUCT/'tests/support/onboarding'))
from fixtures import source_inputs,catalog_inputs,LIMITS,CLOCK
from openbi.connections.duckdb_source import controlled_database
from openbi.connections.snapshot import snapshot
from openbi.catalog.release import CatalogService
from openbi.domain.contracts import CatalogRelease


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    index=[]
    for name in ('energy-demo','parcel-demo'):
        directory=args.output/name;directory.mkdir()
        connection,tables=source_inputs(name)
        source=snapshot(connection,tables,'snap_fixture',CLOCK)
        database=directory/'data.duckdb';controlled_database('write',database,tables,LIMITS)
        repository,ctx,draft,contracts,approval=catalog_inputs(name)
        pub=CatalogService(repository,repository).publish_catalog(draft,approval,ctx,None)
        objects={'connection':connection.model_dump(mode='json'),'snapshot':source.model_dump(mode='json'),
                 'catalog_draft':draft.model_dump(mode='json'),'contracts':[c.model_dump(mode='json') for c in contracts],
                 'confirmation_fixture':approval.model_dump(mode='json'),'policy_fixture':repository.current_policy.model_dump(mode='json'),
                 'publication_result':pub.model_dump(mode='json'),'repository':'test-only storage substitute'}
        if pub.kind=='ok':
            release=repository.releases[pub.value.catalog_release_id]
            objects['catalog_release_fixture']=release.model_dump(mode='json')
            objects['confirmed_contracts_fixture']=[repository.contract_map[id].model_dump(mode='json') for id in release.contract_ids]
        for artifact in repository.artifacts.values():
            if artifact.record_type=='evidence_record':
                content=json.loads(repository.content(repository.workspace,artifact.payload.content_artifact_id))
                if artifact.payload.kind=='full_scan':
                    objects['evidence_fixture']=artifact.model_dump(mode='json')
                    objects['evidence_content']=content
                else:
                    objects['definition_evidence_fixture']=artifact.model_dump(mode='json')
                    objects['catalog_configuration_fixture']=content
        # Product fixture is only metadata; local filesystem data versions remain
        # outside the candidate. The locator is a relative runtime reference.
        write(PRODUCT/'tests/fixtures/onboarding/graphs'/f'{name}.json',objects)
        write(directory/'objects.json',objects)
        hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}
        index.append({'pack_id':name,'data_path':str(database.relative_to(PRODUCT.parent)),
                      'snapshot_hash':source.content_hash,'data_revision':source.data_revision,
                      'rows':sum(t.row_count for t in source.tables),'publication_result':pub.kind,
                      'publication_error':pub.error.code if pub.kind=='error' else None,'artifact_hashes':hashes})
    write(args.output/'index.json',{'sources':index,'scope':'implementation; real storage integration NOT_RUN'})
    print(json.dumps({'sources':[{k:v for k,v in s.items() if k!='artifact_hashes'} for s in index]},ensure_ascii=False))


if __name__=='__main__':main()
