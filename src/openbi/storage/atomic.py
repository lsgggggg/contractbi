"""One short, typed publication scope; failed operations poison the whole transaction."""
from collections.abc import Callable
from threading import get_ident
from typing import TypeVar
from sqlalchemy.engine import Connection
from openbi.domain.contracts import (AccessContext, ArtifactACL, ArtifactRecord, CommitReceipt,
    DashboardDocument, ExecutionBundle, ExecutionRecord, FactSet, GovernedPlan, JobSnapshot,
    QueryEvidence, QueryIR, QueryRecipe, RequestProposal, RequestSubmission, ResultEnvelope,
    RunBinding, TaskEvent, TerminalCommit)
from .errors import StateError
from .repositories import Artifacts, Jobs, Recipes, auxiliary

RunArtifact = (AccessContext | RequestSubmission | RequestProposal | GovernedPlan | QueryIR |
               ExecutionBundle | QueryEvidence | ResultEnvelope | FactSet | ExecutionRecord | ArtifactRecord)
T = TypeVar('T')

class AtomicCommit:
    """Created by UnitOfWork.atomic(). Receipts are provisional until scope exit succeeds."""
    def __init__(self,database,authorizer,connection: Connection):
        self._db,self._auth,self._c=database,authorizer,connection
        self._thread=get_ident()
        self._active=True
        self._failed=False
        self._receipt: CommitReceipt | None=None

    def _perform(self,operation: Callable[[],T]) -> T:
        try:
            if not self._active or self._thread!=get_ident() or self._failed or self._receipt is not None:
                raise StateError('not_ready')
            return operation()
        except BaseException:
            self._failed=True
            raise

    def stage_artifact(self,value: RunArtifact,acl: ArtifactACL) -> RunArtifact:
        def put():
            record=auxiliary(value,'execution_record',value.execution_id,acl.workspace_id) if isinstance(value,ExecutionRecord) else value
            Artifacts(self._db,self._c).put(record,acl)
            return value
        return self._perform(put)

    def stage_recipe(self,workspace_id: str,recipe: QueryRecipe,acl: ArtifactACL) -> None:
        self._perform(lambda: Recipes(self._db,self._c).put(workspace_id,recipe,acl))

    def create_job(self,snapshot: JobSnapshot,actor_id: str,acl: ArtifactACL,*,
                   operation='request',target_id='',version_id: str | None=None) -> JobSnapshot:
        return self._perform(lambda: Jobs(self._db,self._c).create(snapshot,actor_id,acl,
            operation=operation,target_id=target_id,version_id=version_id))

    def advance_job(self,snapshot: JobSnapshot,event: TaskEvent) -> None:
        self._perform(lambda: Jobs(self._db,self._c).advance(snapshot,event))

    def commit_version(self,base: str | None,document: DashboardDocument,recipes: list[QueryRecipe],
                       acl: ArtifactACL,job_terminal: TerminalCommit,binding: RunBinding) -> CommitReceipt:
        from openbi.workspace.versions import VersionService
        self._receipt=self._perform(lambda: VersionService(self._db,self._auth)._commit_version(
            self._c,base,document,recipes,acl,job_terminal,binding))
        return self._receipt

    def commit_answer(self,plan: GovernedPlan,results: list[ResultEnvelope],facts: list[FactSet],
                      acl: ArtifactACL,job_terminal: TerminalCommit) -> CommitReceipt:
        from openbi.workspace.versions import VersionService
        self._receipt=self._perform(lambda: VersionService(self._db,self._auth)._commit_answer(
            self._c,plan,results,facts,acl,job_terminal))
        return self._receipt

    def publish_run(self,binding: RunBinding,expected_binding_revision: int,context: AccessContext,
                    job_terminal: TerminalCommit) -> CommitReceipt:
        from openbi.workspace.run_bindings import BindingService
        self._receipt=self._perform(lambda: BindingService(self._db,self._auth)._publish_run(
            self._c,binding,expected_binding_revision,context,job_terminal))
        return self._receipt

    def _complete(self) -> None:
        if self._failed or self._receipt is None: raise StateError('not_ready')

    def _close(self) -> None:
        self._active=False
