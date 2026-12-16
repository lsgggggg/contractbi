"""Real storage persistence of captured onboarding input; synthetic memory credentials."""
from dataclasses import dataclass
import base64
import json
from pathlib import Path
import shutil
from openbi.config.settings import load_settings
from openbi.connections.resources import ResourceFiles,ResourceService
from openbi.catalog.metrics import parse_configuration
from openbi.onboarding.import_service import ImportService
from openbi.onboarding.manual_confirmation import ManualConfirmation
from pydantic import TypeAdapter
from openbi.domain.contracts import (ResourceRegisterInput,ImportInput,CatalogApproval,
    SourceSnapshot,CatalogDraft,ContractRecord,ArtifactRecord,ContentArtifactRecord,ImportReceipt)
from openbi.domain.hashing import bytes_hash
from openbi.storage import IngestionRepository

PRODUCT=Path(__file__).resolve().parents[3]

def prepared_import():
    """Validate the portable capture anew; no test order or process cache required."""
    value=json.loads((PRODUCT/'tests/fixtures/storage/import-commit.json').read_text())
    data=base64.b64decode(value['database_base64'],validate=True)
    assert bytes_hash(data)==value['database_sha256']
    contents=tuple((ContentArtifactRecord.model_validate(v['record']),
        base64.b64decode(v['base64'],validate=True)) for v in value['contents'])
    assert all(bytes_hash(raw)==record.payload.content_hash for record,raw in contents)
    arguments=(SourceSnapshot.model_validate(value['snapshot']),CatalogDraft.model_validate(value['draft']),
        [ContractRecord.model_validate(v) for v in value['contracts']],
        [TypeAdapter(ArtifactRecord).validate_python(v) for v in value['artifacts']],
        ImportReceipt.model_validate(value['receipt']),value['pack_id'],value['version'],contents)
    return arguments,data

@dataclass
class ImportState:
    state: object
    repository: IngestionRepository
    context: object
    importer: ImportService
    request: ImportInput
    package: Path

    def stage_import(self):
        """Commit captured importer output through the actual storage transaction."""
        (snapshot,draft,contracts,artifacts,receipt,pack_id,version,contents),data=prepared_import()
        previous=self.repository.imported('w_demo',pack_id,version,receipt.manifest_hash)
        if previous is not None:
            # Idempotent request remains an actual onboarding ImportService call.
            result=self.importer.import_data(self.request,self.context)
            assert result.kind=='ok',result
            return result.value
        path=self.state.db.data_dir/'prepared-import.duckdb';path.write_bytes(data)
        self.repository.commit_import(snapshot,draft,contracts,artifacts,path,receipt,pack_id,version,contents)
        return receipt

    def imported(self):
        receipt=self.stage_import()
        if not receipt.reused:
            pack=json.loads((self.package/'pack.yaml').read_text())
            policy_result=self.state.policy(grants=pack['policy_template']['grants'])
            assert policy_result.kind=='ok',policy_result
            self.context=self.state.ctx(action='admin')
            self.repository=IngestionRepository(self.state.db,self.state.auth,self.context)
            self.importer.repository=self.repository
        return receipt

    def approved(self,receipt):
        draft=self.repository.draft('w_demo',receipt.catalog_draft_id)
        contracts=self.repository.contracts('w_demo',draft.contract_ids)
        approval=CatalogApproval(draft_id=draft.draft_id,draft_hash=draft.content_hash,
            contract_ids=draft.contract_ids,evidence_ids=sorted({r.evidence_id for c in contracts for r in c.evidence}),
            decision='confirm',note='synthetic independent integration approval')
        result=ManualConfirmation(self.repository).confirm_catalog(approval,self.context)
        assert result.kind=='ok',result
        return draft,self.repository.confirmation('w_demo',result.value.confirmation_id)


def importer(state,tmp_path,*,configuration=True):
    package=tmp_path/'import_pack';shutil.copytree(PRODUCT/'samples/energy-demo',package)
    pack=json.loads((package/'pack.yaml').read_text())
    context=state.ctx(action='admin')
    repository=IngestionRepository(state.db,state.auth,context)
    settings=load_settings(data_dir=str(state.db.data_dir),allowed_resource_roots=[str(tmp_path)],environ={})
    files=ResourceFiles(settings);resources=ResourceService(files,repository)
    for identifier,path,kind in [('import_manifest',package/'pack.yaml','manifest'),
            ('import_data',package/'data-spec/station_day.csv','csv')]:
        result=resources.register_resource(ResourceRegisterInput(resource_id=identifier,workspace_id='w_demo',
            kind=kind,absolute_path=str(path),expected_file_hash=bytes_hash(path.read_bytes())),context)
        assert result.kind=='ok',result
    names=parse_configuration((package/'semantic/catalog.json').read_bytes()) if configuration else None
    return ImportState(state,repository,context,ImportService(repository,files,names),
        ImportInput(resource_ref='import_data',manifest_ref='import_manifest'),package)
