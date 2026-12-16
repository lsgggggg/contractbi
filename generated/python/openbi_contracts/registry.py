# GENERATED from contracts/models; DO NOT EDIT.
"""Frozen type registry. No directory discovery or untyped fallbacks."""
from pydantic import TypeAdapter
from .common import *
from .roots import *
from .auxiliary import *

ROOT_NAMES = ('ConnectionSpec', 'SourceSnapshot', 'ContractRecord', 'CatalogRelease', 'AccessContext', 'PolicyRelease', 'RequestSubmission', 'RequestProposal', 'EditProposal', 'ClarificationSet', 'GovernedPlan', 'QueryIR', 'ExecutionBundle', 'QueryEvidence', 'ResultEnvelope', 'FactSet', 'DashboardDocument', 'DocumentVersion', 'JobSnapshot', 'TaskEvent')
AUX_NAMES = ('VersionPins', 'FieldRef', 'EvidenceRef', 'ParamValue', 'Predicate', 'TimeWindow', 'ColumnSpec', 'Completeness', 'OutputRefs', 'ErrorInfo', 'BudgetReceipt', 'WorkspaceCreateInput', 'WorkspaceReceipt', 'ResourceRegisterInput', 'ResourceRecord', 'PublicResource', 'CatalogDraft', 'CatalogApproval', 'ConfirmationRecord', 'PublishReceipt', 'EvidenceRecord', 'ConnectionRecord', 'ArtifactACL', 'QueryRecipe', 'ExecutionRecord', 'ModelAttempt', 'PublicAttempt', 'LocalSessionInput', 'SyntheticSessionInput', 'SessionView', 'ClarificationAnswer', 'CancelInput', 'PolicyPublishInput', 'PolicyReceipt', 'ServiceResult', 'PlanResult', 'TerminalCommit', 'CommitReceipt', 'RuntimeSettings', 'ProviderSetting', 'QuerySettings', 'ImportLimits', 'ModelSettings', 'BuildSettings', 'PublicSettings', 'ErrorResponse', 'ImportReceipt', 'VersionSummary', 'CursorPage', 'CursorPageInput', 'HealthReport', 'ProviderConfig', 'PresentationSpec', 'ConnectionReceipt', 'ImportInput', 'CatalogPublishInput', 'SessionCreateInput', 'SafeSessionReceipt', 'AuthorizedCatalog', 'AuthorizedScope', 'PlanningOutput', 'CompilationOutput', 'ExecutionOutput', 'CatalogInspectInput', 'CatalogInspectReceipt', 'CatalogConfirmationReceipt', 'RunBinding', 'RunBindingEntry', 'RefreshRequest', 'DashboardReadView', 'RefreshStatus', 'UpReceipt', 'StopReceipt', 'PreparedInputFile', 'ArtifactRecord', 'ContentArtifact')
AUX_NAMES += ('SamplePackFile', 'SamplePackColumn', 'SamplePackPrimaryKey', 'SamplePackProvenance', 'SamplePackManifest')
AUX_NAMES += ('CatalogMetric',)
_SOURCE_TYPES = {name: globals()[name] for name in ROOT_NAMES + AUX_NAMES}
_SOURCE_TYPES['ServiceResult'] = ServiceResult[CommitReceipt]
_SOURCE_TYPES['PlanResult'] = PlanResult[PlanningOutput]
TYPES = {name: TypeAdapter(value) for name, value in _SOURCE_TYPES.items()}

def adapter(name: str) -> TypeAdapter:
    return TYPES[name]
