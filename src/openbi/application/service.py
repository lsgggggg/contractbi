"""Request orchestration. Model/query work occurs outside storage's publication transaction."""
from collections.abc import Callable
from dataclasses import dataclass
from pydantic import TypeAdapter
from sqlalchemy.exc import SQLAlchemyError
from openbi.domain.contracts import (AccessContext, ArtifactACL, AuthorizedCatalog, BudgetReceipt,
    CatalogRelease, SourceSnapshot, RequestSubmission, RequestProposal, StructuredSubmission,
    StructuredPayload, ClarificationSet, ClarificationAnswer, JobSnapshot, TaskEvent, ModelAttempt,
    PlanningOutput, VersionPins, PresentationSpec, OutputRefs, TerminalCommit, RunBinding, ExecutionRecord,
    RunBindingEntry, RefreshRequest, EditProposal, DocumentVersion, QueryRecipe)
from openbi.domain.protocols import Planner, Compiler, QueryExecutor, FactBuilder, Presenter
from openbi.domain.state_machine import TERMINAL_STATES
from openbi.domain.errors import ERROR_CODES
from openbi.domain.versions import COMPILER_VERSION, CONTRACT_SCHEMA_VERSION, RENDERER_VERSION
from openbi.domain.hashing import canonical_json
from openbi.domain.semantics import validate_domain, validate_facts
from openbi.storage import Database, Artifacts, Jobs, Recipes, Workspaces, UnitOfWork, StateError
from openbi.storage.repositories import envelope, new_id, now, auxiliary
from openbi.workspace import BindingService
from openbi.presentation.bindings import present
from openbi.presentation.edits import apply_edit
from openbi.understanding.proposal import ProposalService, scope_check
from openbi.understanding.clarification import issued, stale, apply_answer
from openbi.observability.redaction import safe_error
from .jobs import Scheduler, created, evolve, event_for, empty_outputs
from .idempotency import body_hash, validate_key, receipt_id, consumed_id
from .cancellation import JobCancellation, Cancelled
from .refresh import select_refresh


@dataclass(frozen=True)
class QueryServices:
    planner: Planner
    compiler: Compiler
    executor: Callable[[str], QueryExecutor]
    facts: FactBuilder


def successful(result):
    if result.kind != 'ok':
        raise StateError(result.error.code)
    return result.value


class RequestService:
    def __init__(self, database: Database, authorizer, settings,
                 queries: QueryServices | Callable[[AccessContext, str, str], QueryServices],
                 proposals: ProposalService, *, presenter: Callable = present,
                 root_guard=None):
        self.db, self.auth, self.settings = database, authorizer, settings
        self.queries, self.proposals, self.presenter = queries, proposals, presenter
        self.bindings = BindingService(database, authorizer)
        self.scheduler = Scheduler(settings.query.queue_capacity)
        self.tokens: dict[str, JobCancellation] = {}
        self.root_guard = root_guard
        self.on_unavailable: Callable[[], None] | None = None

    def guard(self):
        try:
            if self.root_guard is not None:
                self.root_guard.verify()
            self.db.check()
        except (StateError, OSError, SQLAlchemyError):
            if self.on_unavailable is not None:
                self.on_unavailable()
            raise

    def start(self):
        self.guard()
        with self.db.transaction() as connection:
            Jobs(self.db, connection).recover_interrupted()
        self.scheduler.start()

    def close(self):
        for token in list(self.tokens.values()):
            token.signal()
        self.scheduler.close()
        with self.db.transaction() as connection:
            Jobs(self.db, connection).recover_interrupted()

    @staticmethod
    def shell_acl(context):
        return ArtifactACL(workspace_id=context.workspace_id, owner_actor_id=context.actor_id,
            readers=[], required_metric_ids=[], required_column_ids=[], authorization_fingerprint=None)

    def _job(self, connection, context, job_id, *, action='read'):
        self.auth.current(connection, context, action)
        jobs = Jobs(self.db, connection)
        row = jobs.row(context.workspace_id, job_id)
        if row['actor_id'] != context.actor_id:
            raise StateError('access_denied')
        return jobs.get(context.workspace_id, job_id)

    def get(self, context, job_id) -> JobSnapshot:
        with self.db.transaction(write=False) as connection:
            return self._job(connection, context, job_id)

    def events(self, context, job_id, after=0):
        with self.db.transaction(write=False) as connection:
            snapshot = self._job(connection, context, job_id)
            return snapshot, Jobs(self.db, connection).events(context.workspace_id, job_id, after)

    def clarification(self, context, job_id, clarification_id=None) -> ClarificationSet:
        from .clarification_reads import read_clarification
        return read_clarification(self, context, job_id, clarification_id)

    def _claim(self, context, request, key, *, operation='request', target='', version=None, original=None):
        validate_key(key)
        self.guard()
        snapshot = created(request.object_id, context.workspace_id, request.mode, request.output_mode)
        with self.db.transaction() as connection:
            self.auth.current(connection, context, 'edit' if operation == 'edit' else 'query')
            jobs = Jobs(self.db, connection)
            claimed, reused = jobs.claim(context.workspace_id, context.actor_id, operation, target,
                key, body_hash(original or request), snapshot, self.shell_acl(context), version)
            if not reused:
                # Durable replay/body conflicts take precedence over a head
                # changed by the accepted edit. A stale new claim rolls back
                # with this transaction before request/event publication.
                if operation == 'edit':
                    dashboard = self.bindings.dashboard(connection, context.workspace_id, target)
                    if dashboard['head_version_id'] != version:
                        raise StateError('version_conflict')
                Artifacts(self.db, connection).put(request, self.shell_acl(context))
                claimed = evolve(claimed, last_seq=1)
                jobs.advance(claimed, event_for(claimed, 'accepted'))
        return claimed, reused

    def _schedule(self, job, work):
        try:
            self.scheduler.enqueue(work)
        except StateError as error:
            self._failure(job.workspace_id, job.object_id, error.code)
        return job

    def submit(self, context: AccessContext, submission: RequestSubmission, key: str) -> JobSnapshot:
        if submission.workspace_id != context.workspace_id:
            raise StateError('access_denied')
        request = TypeAdapter(RequestSubmission).validate_python({**submission.model_dump(mode='json'),
                                                                  'object_id': new_id('req')})
        job, reused = self._claim(context, request, key, original=submission)
        if not reused:
            self._schedule(job, lambda: self._run(context, job.object_id, request))
        return job

    def _catalog(self, context, identifier=None):
        with self.db.transaction(write=False) as connection:
            self.auth.current(connection, context, 'query')
            identifier = identifier or Workspaces(connection).get(context.workspace_id).active_catalog_id
            if identifier is None:
                raise StateError('not_ready')
            artifacts = Artifacts(self.db, connection)
            catalog = artifacts.get(context.workspace_id, 'catalog_release', identifier, CatalogRelease)
            snapshot = artifacts.get(context.workspace_id, 'source_snapshot', catalog.source_snapshot_id, SourceSnapshot)
        projected = successful(self.auth.authorized_catalog(context, catalog))
        pins = VersionPins(source_snapshot_id=snapshot.object_id, catalog_release_id=catalog.object_id,
            policy_version=context.policy_version, compiler_version=COMPILER_VERSION,
            contract_schema_version=CONTRACT_SCHEMA_VERSION, renderer_version=RENDERER_VERSION)
        return catalog, projected, pins

    def _progress(self, workspace, job_id, stage, *, artifact=None, budget=None):
        self.guard()
        with self.db.transaction() as connection:
            jobs = Jobs(self.db, connection)
            old = jobs.get(workspace, job_id)
            if old.state in TERMINAL_STATES:
                raise Cancelled()
            changes = dict(state='running', outcome=None, clarification_id=None, error=None,
                           last_seq=old.last_seq + 1)
            if budget is not None:
                changes['budget'] = budget.model_dump(mode='json')
            updated = evolve(old, **changes)
            jobs.advance(updated, event_for(updated, stage, kind='artifact_ready' if artifact else 'state_changed',
                                            artifact_ref=artifact))
        return updated

    def _attempt(self, context, job_id, attempt: ModelAttempt, budget: BudgetReceipt):
        # Immutable reservation and completion records share one logical attempt_id.
        identifier = attempt.attempt_id + '_reserved' if attempt.outcome == 'reserved' else attempt.attempt_id
        with self.db.transaction() as connection:
            Artifacts(self.db, connection).put(auxiliary(attempt, 'model_attempt', identifier, context.workspace_id),
                                               self.shell_acl(context))
            jobs = Jobs(self.db, connection)
            old = jobs.get(context.workspace_id, job_id)
            if old.state not in TERMINAL_STATES:
                updated = evolve(old, budget=budget.model_dump(mode='json'), last_seq=old.last_seq + 1)
                jobs.advance(updated, event_for(updated, 'understanding'))

    def record_execution(self, context: AccessContext, job_id: str, record: ExecutionRecord) -> None:
        """Trusted execution sink. Successful result/record publication belongs solely to atomic()."""
        record = ExecutionRecord.model_validate(record.model_dump(mode='json'))
        if record.job_id != job_id or record.state == 'completed' or record.result_id is not None:
            raise StateError('invalid_bindings')
        with self.db.transaction() as connection:
            row = Jobs(self.db, connection).row(context.workspace_id, job_id)
            if row['actor_id'] != context.actor_id:
                raise StateError('access_denied')
            identifier = record.execution_id + '_running' if record.state == 'running' else record.execution_id
            Artifacts(self.db, connection).put(auxiliary(record, 'execution_record', identifier,
                context.workspace_id), self.shell_acl(context))

    def _wait(self, context, job_id, proposal, catalog, value):
        with self.db.transaction() as connection:
            jobs = Jobs(self.db, connection)
            old = jobs.get(context.workspace_id, job_id)
            if old.state in TERMINAL_STATES:
                raise Cancelled()
            clarification = issued(value, old.request_id, proposal, catalog, context)
            artifacts = Artifacts(self.db, connection)
            artifacts.put(proposal, self.shell_acl(context))
            artifacts.put(clarification, self.shell_acl(context))
            waiting = evolve(old, state='waiting_clarification', outcome='clarification',
                clarification_id=clarification.object_id, last_seq=old.last_seq + 1)
            jobs.advance(waiting, event_for(waiting, 'planning', kind='clarification',
                                           artifact_ref=clarification.object_id))
        return waiting

    def _failure(self, workspace, job_id, code):
        with self.db.transaction() as connection:
            jobs = Jobs(self.db, connection)
            old = jobs.get(workspace, job_id)
            if old.state in TERMINAL_STATES:
                return old
            if old.state == 'created':
                old = evolve(old, state='running', last_seq=old.last_seq + 1)
                jobs.advance(old, event_for(old, 'understanding'))
            if old.state == 'waiting_clarification':
                old = evolve(old, state='running', outcome=None, clarification_id=None, last_seq=old.last_seq + 1)
                jobs.advance(old, event_for(old, 'planning'))
            outcome = 'denied' if code == 'access_denied' else 'unsupported' if code in {
                'unsupported_operator', 'unsupported_query_shape', 'unsupported_display', 'unsupported_policy'} else \
                'timeout' if code in {'model_timeout', 'query_timeout'} else 'invalid'
            updated = evolve(old, state='completed' if outcome in {'denied', 'unsupported'} else 'failed',
                outcome=outcome, outputs=empty_outputs().model_dump(mode='json'), clarification_id=None,
                error=safe_error(code, job_id=job_id, stage='terminal').model_dump(mode='json'), last_seq=old.last_seq + 1)
            jobs.advance(updated, event_for(updated, 'terminal', kind='error'))
            return updated

    def _run(self, context, job_id, request, *, proposal=None, refresh=None):
        token = JobCancellation(self.db, context.workspace_id, job_id)
        self.tokens[job_id] = token
        try:
            token.check()
            self._progress(context.workspace_id, job_id, 'understanding')
            if refresh is None:
                catalog, projected, pins = self._catalog(context)
            else:
                catalog, pins = refresh[1].catalog, refresh[1].pins
                projected = successful(self.auth.authorized_catalog(context, catalog))
            if proposal is None:
                proposal = self.proposals.understand(request, projected, context, job_id, token,
                    lambda attempt, receipt: self._attempt(context, job_id, attempt, receipt),
                    live_enabled=self.settings.mode == 'live')
            scope_check(proposal, projected, context)
            with self.db.transaction() as connection:
                Artifacts(self.db, connection).put(proposal, self.shell_acl(context))
            self._progress(context.workspace_id, job_id, 'planning', artifact=proposal.object_id)
            queries = self.queries if isinstance(self.queries, QueryServices) else \
                self.queries(context, job_id, request.object_id)
            planned = queries.planner.plan(proposal, projected, context, pins) if refresh is None else \
                queries.planner.rebuild(refresh[1].recipe, projected, context, pins)
            if planned.kind == 'clarification':
                self._wait(context, job_id, proposal, projected, planned.value)
                return
            prepared = successful(planned)
            if len(prepared.queries) != 1 or len(prepared.recipes) != 1:
                raise StateError('unsupported_query_shape')
            plan = evolve(prepared.plan, request_id=request.object_id, proposal_id=proposal.object_id)
            query = prepared.queries[0]
            if (plan.workspace_id != context.workspace_id or plan.pins != pins or
                query.plan_id != plan.object_id or plan.query_ids != [query.object_id]):
                raise StateError('invalid_bindings')
            scope = successful(self.auth.authorize_query(context, proposal, catalog))
            self._progress(context.workspace_id, job_id, 'compiling')
            compilation = successful(queries.compiler.compile(query, projected, scope))
            bundle, evidence = compilation.bundle, compilation.evidence
            if (bundle.plan_id != plan.object_id or bundle.query_id != query.object_id or
                bundle.workspace_id != context.workspace_id or bundle.pins != pins or
                bundle.authorization_fingerprint != scope.fingerprint or evidence.pins != pins or
                evidence.plan_id != plan.object_id or evidence.query_id != query.object_id or
                evidence.workspace_id != context.workspace_id or not evidence.redacted):
                raise StateError('invalid_bindings')
            validate_domain('ExecutionBundle', bundle.model_dump(mode='json'))
            self._progress(context.workspace_id, job_id, 'executing')
            token.check()
            execution = successful(queries.executor(job_id).execute(compilation.bundle, context, token))
            result, record = execution.result, execution.record
            if (record.job_id != job_id or record.query_id != query.object_id or result.query_id != query.object_id
                or record.result_id != result.object_id or result.execution_id != record.execution_id
                or record.pins != pins or result.pins != pins or result.authorization_fingerprint != scope.fingerprint):
                raise StateError('invalid_bindings')
            validate_domain('ResultEnvelope', result.model_dump(mode='json'),
                {'CatalogRelease': catalog.model_dump(mode='json'), 'QueryIR': query.model_dump(mode='json')})
            facts = successful(queries.facts.build_facts(result))
            validate_facts(facts.model_dump(mode='json'), result.model_dump(mode='json'))
            token.check()
            self._progress(context.workspace_id, job_id, 'binding')
            document = None
            if request.output_mode != 'number' and refresh is None:
                document = successful(self.presenter(plan, [result], [facts], PresentationSpec(
                    display=proposal.display, title=proposal.title if 'title' in proposal.model_fields_set else None,
                    locale=request.locale)))
            acl = ArtifactACL(workspace_id=context.workspace_id, owner_actor_id=context.actor_id, readers=[],
                required_metric_ids=proposal.metric_ids, required_column_ids=scope.dependency_columns,
                authorization_fingerprint=scope.fingerprint)
            recipe = prepared.recipes[0] if refresh is None else refresh[1].recipe
            artifacts = [plan, query, compilation.bundle, compilation.evidence,
                         auxiliary(record, 'execution_record', record.execution_id, context.workspace_id), result, facts]
            for value in artifacts:
                self.db.store.prepare(canonical_json(value.model_dump(mode='json')))
            self._progress(context.workspace_id, job_id, 'committing')
            with self.db.transaction(write=False) as connection:
                old = Jobs(self.db, connection).get(context.workspace_id, job_id)
                stored_context = Artifacts(self.db, connection).row(
                    context.workspace_id, 'access_context', context.object_id)
                if stored_context is not None and Artifacts(self.db, connection).get(
                        context.workspace_id, 'access_context', context.object_id, AccessContext) != context:
                    raise StateError('invalid_bindings')
            token.check()
            binding = None
            if document is not None or refresh is not None:
                view = refresh[0] if refresh else None
                doc = view.version.document_snapshot if view else document
                binding = RunBinding(binding_id=new_id('binding'), workspace_id=context.workspace_id,
                    dashboard_id=doc.object_id, version_id=view.version.object_id if view else new_id('ver'),
                    actor_id=context.actor_id, auth_version=context.auth_version,
                    authorization_fingerprint=scope.fingerprint,
                    revision=refresh[2].expected_binding_revision + 1 if refresh else 1,
                    base_binding_revision=refresh[2].expected_binding_revision if refresh else 0,
                    run_id=new_id('run'), job_id=job_id, mode=refresh[1].mode if refresh else 'create', created_at=now(),
                    entries=[RunBindingEntry(widget_id=w.widget_id, document_query_id=w.query_id,
                        recipe_id=recipe.recipe_id, plan_id=plan.object_id, query_id=query.object_id,
                        execution_id=record.execution_id, result_id=result.object_id, fact_set_id=facts.object_id,
                        evidence_id=compilation.evidence.object_id, pins=pins, data_revision=result.data_revision)
                             for w in doc.widgets])
            outputs = OutputRefs(plan_id=plan.object_id, result_ids=[result.object_id], fact_set_id=facts.object_id,
                document_id=binding.dashboard_id if binding else None, version_id=binding.version_id if binding else None,
                run_binding_id=binding.binding_id if binding else None)
            terminal_job = evolve(old, state='completed', outcome='answered', outputs=outputs.model_dump(mode='json'),
                                  last_seq=old.last_seq + 1, clarification_id=None, error=None)
            terminal = TerminalCommit(job_id=job_id, expected_job_state='running', terminal=terminal_job,
                event=event_for(terminal_job, 'terminal', artifact_ref=outputs.version_id or outputs.fact_set_id))
            self.guard()
            with UnitOfWork(self.db, self.auth).atomic() as tx:
                if stored_context is None:
                    tx.stage_artifact(context, self.shell_acl(context))
                for value in artifacts:
                    tx.stage_artifact(value, acl)
                if refresh is not None:
                    tx.publish_run(binding, refresh[2].expected_binding_revision, context, terminal)
                elif document is not None:
                    tx.commit_version(None, document, [recipe], acl, terminal, binding)
                else:
                    tx.commit_answer(plan, [result], [facts], acl, terminal)
        except Cancelled:
            pass
        except StateError as error:
            self._failure(context.workspace_id, job_id, error.code)
        except (OSError, SQLAlchemyError):
            self._failure(context.workspace_id, job_id, 'storage_unavailable')
        except (ValueError, TypeError) as error:
            code = getattr(error, 'code', str(error).split(':', 1)[0])
            self._failure(context.workspace_id, job_id, code if code in ERROR_CODES else 'invalid_bindings')
        except Exception:
            self._failure(context.workspace_id, job_id, 'invalid_bindings')
        finally:
            self.tokens.pop(job_id, None)

    def cancel(self, context, job_id, key) -> JobSnapshot:
        identifier = receipt_id(context.workspace_id, context.actor_id, 'cancel', job_id, key)
        with self.db.transaction() as connection:
            old = self._job(connection, context, job_id)
            artifacts, jobs = Artifacts(self.db, connection), Jobs(self.db, connection)
            if old.state not in TERMINAL_STATES:
                updated = evolve(old, state='cancelled', outcome='cancelled', outputs=empty_outputs().model_dump(mode='json'),
                    clarification_id=None, error=None, last_seq=old.last_seq + 1)
                event = event_for(updated, 'terminal')
                jobs.advance(updated, event)
            else:
                updated = old
                event = jobs.events(context.workspace_id, job_id, old.last_seq - 1)[0]
            # A typed copy of the actual committed event is a durable cancellation receipt.
            if artifacts.row(context.workspace_id, 'task_event', identifier) is None:
                artifacts.put(evolve(event, object_id=identifier), self.shell_acl(context))
        token = self.tokens.get(job_id)
        if token:
            token.signal()
        return updated

    def answer(self, context, job_id, answer: ClarificationAnswer, key) -> JobSnapshot:
        with self.db.lock:
            return self._answer(context, job_id, answer, key)

    def _answer(self, context, job_id, answer: ClarificationAnswer, key) -> JobSnapshot:
        identifier = receipt_id(context.workspace_id, context.actor_id, 'clarification', job_id, key)
        with self.db.transaction(write=False) as connection:
            job = self._job(connection, context, job_id, action='query')
            artifacts = Artifacts(self.db, connection)
            existing = artifacts.row(context.workspace_id, 'clarification_set', identifier)
            consumed = artifacts.row(context.workspace_id, 'clarification_set', consumed_id(answer.clarification_id))
            if existing or consumed:
                receipt = artifacts.get(context.workspace_id, 'clarification_set', identifier if existing else
                                        consumed_id(answer.clarification_id), ClarificationSet)
                if receipt.request_id != job.request_id or receipt.answered != answer.answers or \
                        receipt.provenance.parents != [answer.clarification_id]:
                    raise StateError('idempotency_conflict')
                return job
            if job.state != 'waiting_clarification' or job.clarification_id != answer.clarification_id:
                raise StateError('version_conflict')
            clarification = artifacts.get(context.workspace_id, 'clarification_set', job.clarification_id, ClarificationSet)
            proposal = artifacts.get(context.workspace_id, 'request_proposal', clarification.provenance.parents[0], RequestProposal)
            request = artifacts.get(context.workspace_id, 'request_submission', job.request_id)
        catalog, projected, _ = self._catalog(context)
        if stale(clarification, projected, context):
            # Reissue IDs and current scope; an old answer never resumes execution.
            fresh = clarification.model_dump(mode='json')
            for question in fresh['questions']:
                question['question_id'] = new_id('question')
                question['options'] = [o for o in question['options'] if
                    question['slot'] != 'metric' or o['value'] in projected.allowed_metric_ids]
                for option in question['options']:
                    option['option_id'] = new_id('option')
            return self._wait(context, job_id, proposal, projected, ClarificationSet.model_validate(fresh))
        updated_proposal = apply_answer(clarification, answer, proposal, projected, context)
        scope_check(updated_proposal, projected, context)
        receipt = evolve(clarification, object_id=identifier, answered=[a.model_dump(mode='json') for a in answer.answers],
            provenance={'origin': 'derived', 'producer': 'openbi', 'parents': [answer.clarification_id]})
        all_answers = [*clarification.answered, *answer.answers]
        complete = len(all_answers) == len(clarification.questions)
        with self.db.transaction() as connection:
            current = self._job(connection, context, job_id, action='query')
            if current != job:
                raise StateError('version_conflict')
            artifacts, jobs = Artifacts(self.db, connection), Jobs(self.db, connection)
            artifacts.put(receipt, self.shell_acl(context))
            artifacts.put(evolve(receipt, object_id=consumed_id(answer.clarification_id)), self.shell_acl(context))
            artifacts.put(updated_proposal, self.shell_acl(context))
            if complete:
                updated = evolve(job, state='running', outcome=None, clarification_id=None, last_seq=job.last_seq + 1)
                jobs.advance(updated, event_for(updated, 'planning'))
            else:
                pending = evolve(clarification, object_id=new_id('clar'), answered=[a.model_dump(mode='json') for a in all_answers],
                    provenance={'origin':'derived', 'producer':'openbi', 'parents':[updated_proposal.object_id]})
                artifacts.put(pending, self.shell_acl(context))
                updated = evolve(job, clarification_id=pending.object_id, last_seq=job.last_seq + 1)
                jobs.advance(updated, event_for(updated, 'planning', kind='clarification', artifact_ref=pending.object_id))
        if complete:
            self._schedule(updated, lambda: self._run(context, job_id, request, proposal=updated_proposal))
        return updated

    def refresh(self, context, dashboard_id, request: RefreshRequest, key) -> JobSnapshot:
        existing = self._replay(context, 'refresh', dashboard_id, key, request)
        if existing is not None:
            return existing
        view = successful(self.bindings.read_view(dashboard_id, context))
        with self.db.transaction(write=False) as connection:
            if self.bindings.dashboard(connection, context.workspace_id, dashboard_id)['head_version_id'] != request.base_version_id:
                raise StateError('version_conflict')
        selection = select_refresh(self.db, context, view, request)
        submission = StructuredSubmission(**envelope('request_submission', new_id('req'), context.workspace_id),
            mode='structured', payload=StructuredPayload(proposal=selection.recipe.proposal),
            locale=view.version.document_snapshot.locale, output_mode='both')
        job, reused = self._claim(context, submission, key, operation='refresh', target=dashboard_id,
                                 version=request.base_version_id, original=request)
        if not reused:
            proposal = evolve(selection.recipe.proposal, object_id=new_id('prop'),
                provenance={'origin':'derived','producer':'openbi','parents':[submission.object_id]})
            self._schedule(job, lambda: self._run(context, job.object_id, submission, proposal=proposal,
                                                  refresh=(view, selection, request)))
        return job

    def edit(self, context, dashboard_id, edit: EditProposal, key) -> JobSnapshot:
        if edit.dashboard_id != dashboard_id or edit.workspace_id != context.workspace_id:
            raise StateError('access_denied')
        existing = self._replay(context, 'edit', dashboard_id, key, edit)
        if existing is not None:
            return existing
        view = successful(self.bindings.read_view(dashboard_id, context))
        if view.binding is None:
            raise StateError('stale_authorization')
        with self.db.transaction(write=False) as connection:
            recipe = Recipes(self.db, connection).get(context.workspace_id, view.binding.entries[0].recipe_id)
        request = StructuredSubmission(**envelope('request_submission', new_id('req'), context.workspace_id),
            mode='structured', payload=StructuredPayload(proposal=recipe.proposal),
            locale=view.version.document_snapshot.locale, output_mode='both')
        job, reused = self._claim(context, request, key, operation='edit', target=dashboard_id,
                                 version=edit.base_version_id, original=edit)
        if not reused:
            self._schedule(job, lambda: self._edit(context, job.object_id, dashboard_id, edit))
        return job

    def _replay(self, context, operation, target, key, body):
        """Read storage's durable receipt before rechecking a target changed by this operation."""
        from sqlalchemy import select
        from openbi.storage import models
        validate_key(key)
        with self.db.transaction(write=False) as connection:
            self.auth.current(connection, context, 'edit' if operation == 'edit' else 'query')
            table = models.idempotency_keys
            row = connection.execute(select(table).where(table.c.workspace_id == context.workspace_id,
                table.c.actor_id == context.actor_id, table.c.operation == operation,
                table.c.target_id == target, table.c.key == key)).mappings().first()
            if row is None:
                return None
            if row['body_hash'] != body_hash(body):
                raise StateError('idempotency_conflict')
            return self._job(connection, context, row['job_id'])

    def _edit(self, context, job_id, dashboard_id, edit):
        try:
            self._progress(context.workspace_id, job_id, 'binding')
            view = successful(self.bindings.read_view(dashboard_id, context))
            with self.db.transaction(write=False) as connection:
                row = self.bindings.dashboard(connection, context.workspace_id, dashboard_id)
                recipes = [Recipes(self.db, connection).get(context.workspace_id, i) for i in
                           sorted({e.recipe_id for e in view.binding.entries})] if view.binding else []
                acl = Artifacts(self.db, connection).acl(context.workspace_id, 'document_version', view.version.object_id)
                old = Jobs(self.db, connection).get(context.workspace_id, job_id)
            prepared = successful(apply_edit(view, edit, current_head_id=row['head_version_id'],
                new_version_id=new_id('ver'), created_by=context.actor_id, created_at=now()))
            binding = evolve(view.binding, binding_id=new_id('binding'), version_id=prepared.object_id,
                revision=1, base_binding_revision=0, job_id=job_id, run_id=new_id('run'), mode='presentation_copy', created_at=now())
            outputs = OutputRefs(plan_id=binding.entries[0].plan_id, result_ids=sorted({e.result_id for e in binding.entries}),
                fact_set_id=binding.entries[0].fact_set_id, document_id=dashboard_id,
                version_id=prepared.object_id, run_binding_id=binding.binding_id)
            updated = evolve(old, state='completed', outcome='answered', outputs=outputs.model_dump(mode='json'), last_seq=old.last_seq + 1)
            terminal = TerminalCommit(job_id=job_id, expected_job_state='running', terminal=updated,
                                       event=event_for(updated, 'terminal', artifact_ref=prepared.object_id))
            self.guard()
            with UnitOfWork(self.db, self.auth).atomic() as tx:
                tx.commit_version(edit.base_version_id, prepared.document_snapshot, recipes, acl, terminal, binding)
        except Cancelled:
            pass
        except StateError as error:
            self._failure(context.workspace_id, job_id, error.code)
        except (OSError, SQLAlchemyError):
            self._failure(context.workspace_id, job_id, 'storage_unavailable')
        except (ValueError, TypeError) as error:
            code = getattr(error, 'code', str(error).split(':', 1)[0])
            self._failure(context.workspace_id, job_id, code if code in ERROR_CODES else 'invalid_bindings')
        except Exception:
            self._failure(context.workspace_id, job_id, 'invalid_bindings')
