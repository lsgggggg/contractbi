from dataclasses import replace
from pathlib import Path
import pytest
from fixtures import source_inputs, LIMITS, PRODUCT, catalog_inputs, CLOCK
from openbi.connections.csv_import import cell, parse_csv, validate_table
from openbi.connections.resources import ResourceFiles, ResourceService
from openbi.connections.errors import IngestionError
from openbi.connections.snapshot import snapshot
from openbi.samplepacks.builtin_energy import canonical_files, generate
from openbi.domain.hashing import bytes_hash, pack_content_hash, content_hash
from openbi.domain.contracts import ResourceRegisterInput
from openbi.config.settings import load_settings


@pytest.mark.parametrize('slug',['root_escape','symlink','hash_mismatch','stale_file','byte_limit','seed_clock','profile','pack_hash'])
def test_paths(slug,tmp_path,monkeypatch):
    settings=load_settings(data_dir=str(tmp_path),allowed_resource_roots=[str(tmp_path)],environ={})
    authorized=[]
    original=type(settings).authorize_resource
    def authorize(self,path):
        authorized.append(path)
        return original(self,path)
    monkeypatch.setattr(type(settings),'authorize_resource',authorize)
    files=ResourceFiles(settings)
    path=tmp_path/'source.csv';path.write_bytes(b'a\n1\n')
    assert files.read(path)[0]==b'a\n1\n' and authorized==[path]
    if slug=='root_escape':
        with pytest.raises(IngestionError): files.read(PRODUCT/'samples/energy-demo/pack.yaml')
    elif slug=='symlink':
        link=tmp_path/'link.csv';link.symlink_to(path)
        with pytest.raises(IngestionError):files.read(link)
    elif slug=='hash_mismatch':
        repo,context,*_=catalog_inputs(); service=ResourceService(files,repo)
        result=service.register_resource(ResourceRegisterInput(resource_id='r1',workspace_id='w_demo',kind='csv',absolute_path=str(path),expected_file_hash=bytes_hash(b'wrong')),context)
        assert result.kind=='error' and result.error.code=='import_rejected' and not repo.artifacts.get(('w_demo','resource_record','r1'))
    elif slug=='stale_file':
        repo,context,*_=catalog_inputs();service=ResourceService(files,repo)
        assert service.register_resource(ResourceRegisterInput(resource_id='r1',workspace_id='w_demo',kind='csv',absolute_path=str(path),expected_file_hash=bytes_hash(path.read_bytes())),context).kind=='ok'
        record=repo.resource('w_demo','r1');path.write_bytes(b'a\n2\n')
        with pytest.raises(IngestionError,match='stale_source'):files.read(path,record)
    elif slug=='byte_limit':
        limited=settings.to_mapping();limited['import_limits']['bytes']=1
        with pytest.raises(IngestionError):ResourceFiles(type(settings).from_mapping(limited)).read(path)
    elif slug=='seed_clock':
        for kwargs in [{'seed':1},{'seed':True},{'reference_clock':'2026-10-02T00:00:00+08:00'}]:
            with pytest.raises(IngestionError):canonical_files(**kwargs)
    elif slug=='profile':
        for profile in ('standard','stress'):
            with pytest.raises(IngestionError,match='unsupported_profile'):generate(tmp_path,profile)
    else:
        from fixtures import raw_pack
        m=raw_pack();items=[(f['relative_path'],(PRODUCT/'samples/energy-demo'/f['relative_path']).read_bytes()) for f in m['files']]
        h=pack_content_hash(m,items)
        assert h==pack_content_hash(m,list(reversed(items)))
        with pytest.raises(ValueError):pack_content_hash(m,[(items[0][0],b'bad'),items[1]])
        m['seed']+=1
        assert h!=pack_content_hash(m,items)


@pytest.mark.parametrize('slug',['headers','columns','integer','decimal','date','null_zero','primary_key','row_limits'])
def test_csv(slug):
    connection,tables=source_inputs('parcel-demo');item=tables[0]
    content=(PRODUCT/'samples/parcel-demo/data-spec/parcel_receipts.csv').read_bytes()
    if slug=='headers':
        for malformed in [b'a,a\n1,2\n',b',b\n1,2\n',b'\xff',b'depot_key,delivery_date,parcel_units\nX,2026-08-01\n']:
            with pytest.raises(IngestionError):parse_csv(malformed,item.table,connection,LIMITS)
    elif slug=='columns':
        with pytest.raises(IngestionError):parse_csv(content.replace(b'parcel_units',b'wrong_name'),item.table,connection,LIMITS)
    elif slug=='integer':
        assert cell('0','integer',False)==0
        for v in ('1.0','1e2','true','9007199254740992'):
            with pytest.raises(IngestionError):cell(v,'integer',False)
    elif slug=='decimal':
        assert cell('12.5','decimal',False)=='12.50'
        for v in ('NaN','1e2','1.001','10000000000','9'*2001):
            with pytest.raises(IngestionError):cell(v,'decimal',False)
    elif slug=='date':
        with pytest.raises(IngestionError):cell('2026-02-30','date',False)
    elif slug=='null_zero':
        assert cell('','decimal',True) is None and cell('0.00','decimal',True)=='0.00'
        with pytest.raises(IngestionError):cell('','integer',False)
    elif slug=='primary_key':
        with pytest.raises(IngestionError):validate_table(replace(item,rows=(*item.rows,item.rows[0])))
        with pytest.raises(IngestionError):validate_table(replace(item,rows=({**item.rows[0],'f_depot':None},)))
    else:
        with pytest.raises(IngestionError):parse_csv(content,item.table,connection,LIMITS.model_copy(update={'rows':3}))
        with pytest.raises(IngestionError):parse_csv(content,item.table,connection,LIMITS.model_copy(update={'columns':2}))


def test_replaced_resource_root(tmp_path):
    root=tmp_path/'approved';root.mkdir();(root/'source.csv').write_bytes(b'a\n1\n')
    files=ResourceFiles(load_settings(data_dir=str(root),allowed_resource_roots=[str(root)],environ={}))
    root.rename(tmp_path/'retained-old-root');root.mkdir();(root/'source.csv').write_bytes(b'a\n1\n')
    with pytest.raises(IngestionError,match='stale_source'):
        files.read(root/'source.csv')
