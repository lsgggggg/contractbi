"""Case-owned management observations; never change a call or its outcome."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4


def current_case_id():
    # Pytest supplies the frozen parametrized ID, including before driver setup.
    match = re.search(r'\[(execution\.[A-Za-z0-9_.]+)\]', os.environ.get('PYTEST_CURRENT_TEST', ''))
    return match.group(1) if match else 'execution.support.management'


def request_identifiers(request, workspace):
    # Public references only: no path, nonce, session credential or request body.
    fields = ('object_id', 'request_id', 'workspace_id', 'resource_id', 'resource_ref',
              'manifest_ref', 'draft_id', 'draft_hash', 'confirmation_id',
              'base_catalog_release_id', 'base_policy_version', 'actor_id')
    return {'workspace_id': workspace, **{name: getattr(request, name)
        for name in fields if getattr(request, name, None) is not None}}


def safe_observation(value, private_values=()):
    if isinstance(value, dict):
        private_fields = {'cookie_token', 'csrf_token', 'bootstrap_token',
                          'instance_nonce', 'session_id', 'canonical_path', 'absolute_path'}
        return {key: '[REDACTED]' if key in private_fields else safe_observation(item, private_values)
                for key, item in value.items()}
    if isinstance(value, list):
        return [safe_observation(item, private_values) for item in value]
    if isinstance(value, str):
        for item in private_values:
            if item:
                value = value.replace(item, '[REDACTED]')
    return value


class ManagementJournal:
    def __init__(self, case_id, path=None, private_values=()):
        self.case_id, self.path, self.records = case_id, path, []
        self.private_values = private_values

    @contextmanager
    def observe(self, operation, identifiers):
        record = {'case_id': self.case_id, 'operation': operation,
            'diagnostic_call_id': uuid4().hex, 'request_identifiers': identifiers,
            'started_at': datetime.now(timezone.utc).isoformat(),
            'stage': 'input_validation', 'ok': None, 'reply': None}
        started = monotonic()
        self.records.append(record)
        try:
            yield record
        except BaseException as error:
            record['exception'] = {'type': type(error).__name__,
                'message': str(error) if getattr(error, 'code', None) is not None else 'management call raised',
                'code': getattr(error, 'code', None)}
            raise
        finally:
            record['ended_at'] = datetime.now(timezone.utc).isoformat()
            record['elapsed_seconds'] = monotonic() - started
            safe = safe_observation(record, self.private_values)
            if safe != record:
                record.clear(); record.update(safe, private_values_redacted=True)
            # Successful calls retain identifiers/timing; refused or malformed
            # replies and exceptions retain the complete received reply.
            if record['ok'] is True and 'exception' not in record:
                record.pop('reply')
            if self.path is not None:
                try:
                    path = Path(self.path)
                    assert not path.resolve().is_relative_to(Path(__file__).resolve().parents[3])
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps({'case_id': self.case_id,
                        'management_calls': self.records}, ensure_ascii=False, indent=2) + '\n')
                except Exception as error:
                    # Preserve the original reply/exception. The in-memory case
                    # observation still contains both diagnostics and this error.
                    record['diagnostic_write_error'] = {'type': type(error).__name__}


class CaseObservations(dict):
    def __init__(self, values):
        super().__init__(values)
        self.case_id = current_case_id()

    def items(self):
        # The existing finally block may run before a new driver window exists.
        # An earlier case's window must not be attributed to that failure.
        return super().items() if self.case_id == current_case_id() else {}.items()


def management_journal(local):
    case_id = current_case_id()
    journal = getattr(local, '_execution_management_journal', None)
    if journal is None or journal.case_id != case_id:
        evidence = os.environ.get('OPENBI_execution_CASE_EVIDENCE')
        path = Path(evidence) / (case_id + '.management.json') if evidence else None
        private_values = [local.installation.identity.instance_nonce, local.installation.admin_ref,
                          str(Path(__file__).resolve().parents[4]), str(Path.home())]
        runtime_path = getattr(local.runtime, 'path', None)
        if runtime_path is not None:
            private_values.append(str(runtime_path))
        journal = local._execution_management_journal = ManagementJournal(case_id, path, tuple(private_values))
        local._execution_last_window = None
    local.runtime.observations['management_calls'] = journal.records
    # The existing case finally block consumes this even if the preceding
    # baseline import fails before a driver window has been opened.
    if getattr(local, '_execution_last_window', None) is None:
        local._execution_last_window = CaseObservations({})
    local._execution_last_window['management_calls'] = journal.records
    return journal
