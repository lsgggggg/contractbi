from dataclasses import replace
import hashlib
import json
from pathlib import Path
import shutil
import pytest
from fixtures import PRODUCT, source_inputs, LIMITS, catalog_inputs, context, CLOCK, configuration_input
from memory_repository import MemoryRepository
from variations import construct,renamed_csv
from reference import check_oracle
from openbi.catalog.release import CatalogService
from openbi.onboarding.manual_confirmation import ManualConfirmation
from openbi.connections.resources import ResourceFiles,ResourceService
from openbi.connections.csv_import import parse_csv,TableData
from openbi.connections.duckdb_source import controlled_database,scan_database
from openbi.connections.snapshot import snapshot
from openbi.connections.errors import IngestionError
from openbi.samplepacks.builtin_energy import generate,canonical_files
from openbi.onboarding.import_service import ImportService
from openbi.domain.contracts import (
    ResourceRegisterInput,ImportInput,PhysicalTable,PhysicalColumn,CatalogApproval,
    CatalogInspectInput,CatalogPublishInput,ConnectionSpec,ScopeEntry,PolicyRelease,
)
from openbi.domain.hashing import bytes_hash,content_hash,canonical_json
from openbi.config.settings import load_settings


def file_service(tmp_path,name='energy-demo'):
    package=tmp_path/'pack';shutil.copytree(PRODUCT/'samples'/name,package)
    repo,ctx,*_=catalog_inputs(name)
    # Isolate source definitions from the import's fresh graph.
    repo.snapshots.clear();repo.drafts.clear();repo.contract_map.clear()
    analysis=tmp_path/'analysis';analysis.mkdir()
    settings=load_settings(data_dir=str(analysis),allowed_resource_roots=[str(tmp_path)],environ={})
    files=ResourceFiles(settings)
    service=ResourceService(files,repo)
    manifest=package/'pack.yaml';data=package/'data-spec'/('station_day.csv' if name=='energy-demo' else 'parcel_receipts.csv')
    for id,path,kind in [('res_manifest',manifest,'manifest'),('res_data',data,'csv')]:
        outcome=service.register_resource(ResourceRegisterInput(resource_id=id,workspace_id=repo.workspace,
            kind=kind,absolute_path=str(path),expected_file_hash=bytes_hash(path.read_bytes())),ctx)
        assert outcome.kind=='ok'
    configuration_raw,_=files.read(package/'semantic/catalog.json')
    from openbi.catalog.metrics import parse_configuration
    return repo,ctx,ImportService(repo,files,parse_configuration(configuration_raw)),package


@pytest.mark.parametrize('slug',['energy_regeneration','idempotent_load','failure_preserves_old','half_import','fifteen_rows','parcel_four_rows','renamed_input','no_tenant','remove_samples','unit_conflict','coverage_gap','synthetic_boundary'])
def test_integration(slug,tmp_path):
    if slug=='energy_regeneration':
        dirs=[tmp_path/'one',tmp_path/'two']
        for d in dirs:d.mkdir()
        a,b=[generate(d) for d in dirs]
        assert a==b and a['rows']==15
        for relative,raw in canonical_files():
            assert (dirs[0]/relative).read_bytes()==(dirs[1]/relative).read_bytes()==(PRODUCT/'samples/energy-demo'/relative).read_bytes()==raw
    elif slug=='idempotent_load':
        repo,ctx,service,_=file_service(tmp_path)
        first=service.import_data(ImportInput(resource_ref='res_data',manifest_ref='res_manifest'),ctx)
        assert first.kind=='ok',first
        second=service.import_data(ImportInput(resource_ref='res_data',manifest_ref='res_manifest'),ctx)
        assert second.kind=='ok' and second.value.reused and second.value.source_snapshot_id==first.value.source_snapshot_id
        assert len(repo.snapshots)==1 and repo.active is None
    elif slug=='failure_preserves_old':
        repo,ctx,service,package=file_service(tmp_path)
        repo.active='cat_previous'
        (package/'data-spec/station_day.csv').write_bytes(b'bad\n')
        result=service.import_data(ImportInput(resource_ref='res_data',manifest_ref='res_manifest'),ctx)
        assert result.kind=='error' and result.error.code=='stale_source' and repo.active=='cat_previous' and not repo.snapshots
    elif slug=='half_import':
        connection,items=source_inputs('parcel-demo')
        duplicate=replace(items[0],table=items[0].table.model_copy(update={'table_id':'t_second'}))
        with pytest.raises(IngestionError):controlled_database('write',tmp_path/'candidate.duckdb',(*items,duplicate),LIMITS)
        # A failed private candidate is retained; no repository/pointer is touched.
        assert (tmp_path/'candidate.duckdb').is_file()
    elif slug=='fifteen_rows':
        connection,items=source_inputs()
        source=snapshot(connection,items,'snap_fifteen',CLOCK)
        assert sum(t.row_count for t in source.tables)==15
        fact=next(t for t in items if t.table.table_id=='t_energy')
        assert len(fact.rows)==12 and sum(r['f_used'] is None for r in fact.rows)==1
        assert any(r['f_used']=='0.00' for r in fact.rows)
    elif slug=='parcel_four_rows':
        connection,items=source_inputs('parcel-demo');path=tmp_path/'parcel.duckdb'
        controlled_database('write',path,items,LIMITS)
        duck=connection.model_copy(update={'kind':'duckdb'})
        read=scan_database(path,tuple(t.table for t in items),duck,LIMITS)
        assert len(read[0].rows)==4 and snapshot(connection,items,'s1').content_hash==snapshot(duck,read,'s2').content_hash
        assert sum(r['f_parcels'] for r in read[0].rows)==17
    elif slug in ('renamed_input','no_tenant','remove_samples'):
        raw=renamed_csv(tmp_path/'different.csv')
        connection,items=source_inputs('parcel-demo')
        table=PhysicalTable(table_id='t_other',physical_schema='main',physical_name='unrelated_table',columns=[
            PhysicalColumn(column_id='f_branch',physical_name='branch_key',logical_type='string',nullable=False),
            PhysicalColumn(column_id='f_event',physical_name='event_day',logical_type='date',nullable=False),
            PhysicalColumn(column_id='f_items',physical_name='item_count',logical_type='integer',nullable=False)],
            primary_key=['f_branch','f_event'],row_count=None,uniqueness='unknown')
        spec=connection.model_copy(update={'scope':[ScopeEntry(table_id='t_other',column_ids=['f_branch','f_event','f_items'])]})
        before={p.relative_to(PRODUCT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in (PRODUCT/'src/openbi/connections').glob('*.py')}
        result=parse_csv(raw,table,spec,LIMITS)
        controlled_database('write',tmp_path/'renamed.duckdb',(result,),LIMITS)
        assert len(result.rows)==3 and sum(row['f_items'] for row in result.rows)==18
        after={p.relative_to(PRODUCT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in (PRODUCT/'src/openbi/connections').glob('*.py')}
        assert before==after
        assert 'tenant' not in raw.decode() and 'station' not in raw.decode()
        if slug=='remove_samples':
            # Execute a copied core with no samples tree, not a source-text test.
            import os,subprocess,sys
            isolated=tmp_path/'core-only';package=isolated/'src/openbi';package.mkdir(parents=True)
            for leaf in ('domain','connections'):
                shutil.copytree(PRODUCT/'src/openbi'/leaf,package/leaf,ignore=shutil.ignore_patterns('__pycache__'))
            script=isolated/'probe.py'
            script.write_text('''from pathlib import Path
import json,sys
sys.path.insert(0,str(Path(__file__).parent/'src'))
from openbi.domain.contracts import ConnectionSpec,PhysicalTable,ImportLimits
from openbi.connections.csv_import import parse_csv
from openbi.connections.duckdb_source import controlled_database
def main():
    root=Path(__file__).parent
    data=json.loads((root/'input.json').read_text())
    table=PhysicalTable.model_validate_json(json.dumps(data['table']))
    spec=ConnectionSpec.model_validate_json(json.dumps(data['connection']))
    result=parse_csv((root/'input.csv').read_bytes(),table,spec,ImportLimits(bytes=5242880,rows=10000,columns=64))
    controlled_database('write',root/'data.duckdb',(result,),ImportLimits(bytes=5242880,rows=10000,columns=64))
    assert len(result.rows)==3 and sum(row['f_items'] for row in result.rows)==18
if __name__=='__main__':main()
''')
            (isolated/'input.csv').write_bytes(raw)
            (isolated/'input.json').write_text(json.dumps({'table':table.model_dump(mode='json'),'connection':spec.model_dump(mode='json')}))
            result=subprocess.run([sys.executable,str(script)],cwd=isolated,env=os.environ.copy(),
                stdin=subprocess.DEVNULL,capture_output=True,timeout=30)
            assert result.returncode==0,result.stderr.decode()
            assert (isolated/'data.duckdb').is_file() and not (isolated/'samples').exists()
    elif slug=='unit_conflict':
        repo,ctx,draft,contracts,approval=catalog_inputs('parcel-demo')
        bad=contracts[0].model_copy(update={'unit':'箱'})
        repo.contract_map[bad.object_id]=bad
        result=CatalogService(repo,repo).publish_catalog(draft,approval,ctx,None)
        assert result.kind=='error' and result.error.code=='invalid_contract' and repo.active is None and repo.publish_calls==0
    elif slug=='coverage_gap':
        construct('V1',tmp_path/'v1');connection,items=source_inputs()
        fact=next(t for t in items if t.table.table_id=='t_energy')
        raw=(tmp_path/'v1/data-spec/station_day.csv').read_bytes()
        changed=parse_csv(raw,fact.table,connection,LIMITS,fact.units)
        assert len(changed.rows)==11 and ('C','2026-09-30') not in {(r['f_site'],r['f_day']) for r in changed.rows}
        source=snapshot(connection,tuple(changed if t is fact else t for t in items),'snap_missing')
        assert next(t.row_count for t in source.tables if t.table_id=='t_energy')==11
        # Completeness oracle is independent; actual query coverage belongs execution.
        expected=json.loads((PRODUCT/'tests/fixtures/onboarding/variations/V1.json').read_text())['expected']
        assert expected['expected_rows']==[[None]] and expected['completeness']['expected_entities']==3
    else:
        repo,ctx,draft,contracts,approval=catalog_inputs('parcel-demo')
        bad=ctx.model_copy(update={'identity_mode':'synthetic'})
        result=CatalogService(repo,repo).publish_catalog(draft,approval,bad,None)
        assert result.kind=='error' and result.error.code=='access_denied' and repo.publish_calls==0


@pytest.mark.parametrize('slug',['confirm_inspect','approval_hash','missing_contract','missing_evidence','stale_source','policy_dependencies','old_base','same_base_race','storage_failure','evidence_hash','scope_hidden','oracle'])
def test_lifecycle(slug,tmp_path):
    repo,ctx,draft,contracts,approval=catalog_inputs('parcel-demo');service=CatalogService(repo,repo)
    if slug=='confirm_inspect':
        inspected=service.inspect_catalog(CatalogInspectInput(draft_id=draft.draft_id),ctx)
        assert inspected.kind=='ok' and inspected.value.diagnostics==[] and not repo.confirmations and repo.active is None
        confirmed=ManualConfirmation(repo).confirm_catalog(approval.approval,ctx)
        assert confirmed.kind=='ok' and repo.active is None
        result=service.publish_catalog_request(CatalogPublishInput(draft_id=draft.draft_id,confirmation_id=confirmed.value.confirmation_id,base_catalog_release_id=None),ctx)
        assert result.kind=='ok' and repo.active==result.value.catalog_release_id
    elif slug in ('approval_hash','missing_contract','missing_evidence'):
        change={'draft_hash':bytes_hash(b'wrong')} if slug=='approval_hash' else {'contract_ids':draft.contract_ids[:-1]} if slug=='missing_contract' else {'evidence_ids':[]}
        request=approval.approval.model_copy(update=change)
        result=ManualConfirmation(repo).confirm_catalog(request,ctx)
        assert result.kind=='error' and result.error.code=='invalid_contract' and not repo.confirmations and repo.active is None
    elif slug=='stale_source':
        repo.snapshots.clear()
        result=service.publish_catalog(draft,approval,ctx,None)
        assert result.kind=='error' and result.error.code=='stale_source' and repo.publish_calls==0
    elif slug=='policy_dependencies':
        data=repo.current_policy.model_dump(mode='json');data['grants'][1]['column_ids']=['f_parcels'];data['content_hash']=content_hash('policy_release',data)
        repo.current_policy=PolicyRelease.model_validate_json(canonical_json(data))
        result=service.publish_catalog(draft,approval,ctx,None)
        assert result.kind=='error' and result.error.code=='access_denied' and repo.publish_calls==0
    elif slug=='old_base':
        first=service.publish_catalog(draft,approval,ctx,None);assert first.kind=='ok'
        result=service.publish_catalog(draft,approval,ctx,None)
        assert result.kind=='error' and result.error.code=='version_conflict' and repo.active==first.value.catalog_release_id and len(repo.releases)==1
    elif slug=='same_base_race':
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as threads:
            futures=[threads.submit(service.publish_catalog,draft,approval,ctx,None) for _ in range(2)]
            outcomes=[f.result() for f in futures]
        assert sorted(r.kind for r in outcomes)==['error','ok'] and len(repo.releases)==1
        assert next(r for r in outcomes if r.kind=='error').error.code=='version_conflict'
    elif slug=='storage_failure':
        repo.fail_commit=True
        result=service.publish_catalog(draft,approval,ctx,None)
        assert result.kind=='error' and result.error.code=='storage_unavailable' and repo.active is None and not repo.releases
    elif slug=='evidence_hash':
        repo.blobs[('w_demo','content_fixture')]=b'changed'
        result=service.publish_catalog(draft,approval,ctx,None)
        assert result.kind=='error' and result.error.code=='invalid_contract' and repo.publish_calls==0
    elif slug=='scope_hidden':
        from openbi.domain.contracts import FieldExpression,FieldRef
        bad=contracts[0].model_copy(update={'expression':FieldExpression(kind='field',field=FieldRef(table_id='t_parcel',column_id='f_secret'))})
        repo.contract_map[bad.object_id]=bad
        result=service.publish_catalog(draft,approval,ctx,None)
        assert result.kind=='error' and result.error.code=='invalid_contract' and repo.publish_calls==0
    else:
        result=check_oracle(PRODUCT)
        assert result['parcel']['all']==17 and result['Q01_Q14']['Q04']==[['72.00']]


def test_hidden_physical_column(tmp_path):
    connection,items=source_inputs('parcel-demo');item=items[0]
    hidden=PhysicalColumn(column_id='f_secret',physical_name='secret_cost',logical_type='decimal',nullable=False)
    expanded=replace(item,table=item.table.model_copy(update={'columns':[*item.table.columns,hidden]}),
        rows=tuple({**r,'f_secret':'999.00'} for r in item.rows))
    path=tmp_path/'with_hidden.duckdb';controlled_database('write',path,(expanded,),LIMITS)
    read=scan_database(path,(expanded.table,),connection.model_copy(update={'kind':'duckdb'}),LIMITS)
    source=snapshot(connection,read,'snap_scoped')
    assert all(c.column_id!='f_secret' for t in source.tables for c in t.columns)
    assert all('f_secret' not in row for t in read for row in t.rows)


def test_duckdb_decimal_precision(tmp_path):
    import duckdb
    connection,items=source_inputs('parcel-demo');item=items[0]
    path=tmp_path/'precision.duckdb'
    with duckdb.connect(str(path),config={'threads':'2','enable_external_access':'false'}) as db:
        db.execute('CREATE TABLE precision_input (depot_key VARCHAR,delivery_date DATE,parcel_units DECIMAL(12,3))')
        db.execute('INSERT INTO precision_input VALUES (?,?,?)',['X','2026-08-01','1.001'])
    table=item.table.model_copy(update={'physical_name':'precision_input','columns':[
        c.model_copy(update={'logical_type':'decimal'}) if c.column_id=='f_parcels' else c for c in item.table.columns]})
    with pytest.raises(IngestionError,match='import_rejected'):
        scan_database(path,(table,),connection.model_copy(update={'kind':'duckdb'}),LIMITS)
