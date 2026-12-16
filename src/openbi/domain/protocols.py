"""Frozen contract service ABI (v1); no implementation imports.

Trusted access contexts/operator IDs originate from storage sessions or protected
admin IPC, never from request payloads. ServiceResult/PlanResult are the single
contract-source PEP 695 generic aliases, not separately defined return shapes.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from .contracts import (
    ID, Action, NonNegativeInt, AccessContext, ArtifactACL, AuthorizedCatalog,
    AuthorizedScope, CatalogApproval, CatalogDraft, CatalogInspectInput,
    CatalogInspectReceipt, CatalogConfirmationReceipt, CatalogPublishInput,
    CatalogRelease, CommitReceipt, CompilationOutput, ConfirmationRecord,
    DashboardDocument, ExecutionBundle, ExecutionOutput, FactSet, GovernedPlan,
    ImportInput, ImportReceipt, PlanResult, PlanningOutput, PolicyPublishInput,
    PolicyReceipt, PresentationSpec, PublicResource, PublishReceipt, QueryIR,
    QueryRecipe, RequestProposal, ResourceRegisterInput, ResultEnvelope,
    RunBinding, SafeSessionReceipt, ServiceResult, SessionCreateInput,
    TerminalCommit, VersionPins, WorkspaceCreateInput, WorkspaceReceipt,
)


@runtime_checkable
class CancellationToken(Protocol):
    """Read-only cancellation observation; no client callback is accepted."""

    def is_cancelled(self) -> bool: ...


class AccessResolver(Protocol):
    """storage policy/authorize.py; refusal returns access_denied."""

    def resolve_access(self, session_id: ID, workspace_id: ID,
                       action: Action) -> ServiceResult[AccessContext]: ...


class QueryAuthorizer(Protocol):
    """storage computes the current scope, dependencies and row predicates."""

    def authorize_query(self, context: AccessContext, proposal: RequestProposal,
                        catalog: CatalogRelease) -> ServiceResult[AuthorizedScope]: ...


class CatalogPublisher(Protocol):
    """onboarding semantics + storage transaction; base CAS and active-pointer update are atomic."""

    def publish_catalog(self, draft: CatalogDraft, approval: ConfirmationRecord,
                        context: AccessContext,
                        base_catalog_release_id: ID | None) -> ServiceResult[PublishReceipt]: ...


class Planner(Protocol):
    """execution supports success/error/clarification/unsupported/denied."""

    def plan(self, proposal: RequestProposal, catalog: AuthorizedCatalog,
             context: AccessContext, pins: VersionPins) -> PlanResult[PlanningOutput]: ...


class Compiler(Protocol):
    """execution compiles the approved IR and produces redacted query evidence."""

    def compile(self, ir: QueryIR, catalog: AuthorizedCatalog,
                scope: AuthorizedScope) -> ServiceResult[CompilationOutput]: ...


class QueryExecutor(Protocol):
    """execution failure records go to the controlled sink; no fabricated result."""

    def execute(self, bundle: ExecutionBundle, current_context: AccessContext,
                cancellation: CancellationToken) -> ServiceResult[ExecutionOutput]: ...


class FactBuilder(Protocol):
    """execution ties every fact to an actual complete result cell."""

    def build_facts(self, result: ResultEnvelope) -> ServiceResult[FactSet]: ...


class Presenter(Protocol):
    """workbench pure function: consumes explicit PresentationSpec and does not read state."""

    def present(self, plan: GovernedPlan, results: list[ResultEnvelope],
                facts: list[FactSet], spec: PresentationSpec) -> ServiceResult[DashboardDocument]: ...


class VersionCommitter(Protocol):
    """storage all-or-nothing CAS/ACL/artifacts/version/binding/job/event commit."""

    def commit_version(self, base: ID | None, document: DashboardDocument,
                       recipes: list[QueryRecipe], acl: ArtifactACL,
                       job_terminal: TerminalCommit,
                       binding: RunBinding) -> ServiceResult[CommitReceipt]: ...


class AnswerCommitter(Protocol):
    """storage number answers still commit plan/results/facts and terminal event."""

    def commit_answer(self, plan: GovernedPlan, results: list[ResultEnvelope],
                      facts: list[FactSet], acl: ArtifactACL,
                      job_terminal: TerminalCommit) -> ServiceResult[CommitReceipt]: ...


class RunPublisher(Protocol):
    """storage publishes only an authorized complete binding under revision CAS."""

    def publish_run(self, binding: RunBinding,
                    expected_binding_revision: NonNegativeInt,
                    context: AccessContext,
                    job_terminal: TerminalCommit) -> ServiceResult[CommitReceipt]: ...


class InstallationAdministration(Protocol):
    """storage; operator_actor_id is derived from verified installation peer identity."""

    def create_workspace(self, request: WorkspaceCreateInput,
                         operator_actor_id: ID) -> ServiceResult[WorkspaceReceipt]: ...

    def create_session(self, request: SessionCreateInput,
                       operator_actor_id: ID) -> ServiceResult[SafeSessionReceipt]: ...


class ResourceAdministration(Protocol):
    """onboarding local resource registration; absolute paths remain internal inputs."""

    def register_resource(self, request: ResourceRegisterInput,
                          context: AccessContext) -> ServiceResult[PublicResource]: ...


class ImportAdministration(Protocol):
    """onboarding imports only pre-registered data and manifest resource references."""

    def import_data(self, request: ImportInput,
                    context: AccessContext) -> ServiceResult[ImportReceipt]: ...


class CatalogAdministration(Protocol):
    """onboarding fixed IPC operations; no arbitrary module/function dispatch.

    The request facade resolves immutable draft/confirmation references and
    delegates to CatalogPublisher.publish_catalog with the explicit base CAS.
    """

    def inspect_catalog(self, request: CatalogInspectInput,
                        context: AccessContext) -> ServiceResult[CatalogInspectReceipt]: ...

    def confirm_catalog(self, approval: CatalogApproval,
                        context: AccessContext) -> ServiceResult[CatalogConfirmationReceipt]: ...

    def publish_catalog_request(self, request: CatalogPublishInput,
                                context: AccessContext) -> ServiceResult[PublishReceipt]: ...


class PolicyAdministration(Protocol):
    """storage; the current admin context and policy version CAS are required."""

    def publish_policy(self, request: PolicyPublishInput,
                       context: AccessContext) -> ServiceResult[PolicyReceipt]: ...


__all__ = [
    "CancellationToken", "AccessResolver", "QueryAuthorizer", "CatalogPublisher",
    "Planner", "Compiler", "QueryExecutor", "FactBuilder", "Presenter",
    "VersionCommitter", "AnswerCommitter", "RunPublisher",
    "InstallationAdministration", "ResourceAdministration", "ImportAdministration",
    "CatalogAdministration", "PolicyAdministration",
]
