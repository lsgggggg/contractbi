"""A single administrator-selected provider, one initial call and at most one repair."""
import asyncio
from collections.abc import Callable
from time import monotonic
from openbi.domain.contracts import AuthorizedCatalog, ModelAttempt, ModelSettings, RequestProposal
from openbi.domain.hashing import canonical_json, bytes_hash
from openbi.domain.protocols import CancellationToken
from openbi.storage.repositories import new_id, now
from openbi.storage.errors import StateError
from openbi.application.cancellation import Cancelled
from openbi.observability.redaction import safe_error
from .attempts import Attempts, AttemptSink
from .compatible_http import CompatibleHTTP
from .egress import messages


class ModelGateway:
    def __init__(self, settings: ModelSettings, credential: Callable[[str], str | None],
                 *, adapter: CompatibleHTTP | None = None):
        if len(settings.providers) > 1 or settings.max_attempts not in (1, 2):
            raise StateError('invalid_contract')
        self.settings, self.credential = settings, credential
        self.adapter = adapter or CompatibleHTTP()

    def configured(self) -> bool:
        return bool(self.settings.providers and self.credential(self.settings.providers[0].secret_ref))

    def generate(self, text: str, provider_id: str, catalog: AuthorizedCatalog,
                 job_id: str, cancellation: CancellationToken, sink: AttemptSink,
                 decode: Callable[[str], RequestProposal]) -> RequestProposal:
        providers = self.settings.providers
        if len(providers) != 1 or providers[0].provider_id != provider_id:
            raise StateError('model_unavailable')
        provider = providers[0]
        credential = self.credential(provider.secret_ref)
        if not credential:
            raise StateError('model_unavailable')
        if '\r' in credential or '\n' in credential:
            raise StateError('model_unavailable')
        deadline = monotonic() + self.settings.timeout_seconds
        attempts = Attempts(self.settings.max_attempts, sink)
        for ordinal in range(1, self.settings.max_attempts + 1):
            if cancellation.is_cancelled():
                raise Cancelled()
            if monotonic() >= deadline:
                raise StateError('model_timeout')
            payload = self.adapter.payload(provider, messages(text, catalog, repair=ordinal == 2),
                                           self.settings.max_output_tokens)
            attempt = ModelAttempt(attempt_id=new_id('attempt'), job_id=job_id, ordinal=ordinal,
                purpose='initial' if ordinal == 1 else 'repair', provider_id=provider.provider_id,
                started_at=now(), ended_at=None, outcome='reserved', input_tokens=None,
                output_tokens=None, usage_status='unknown', error=None,
                request_hash=bytes_hash(canonical_json(payload)))
            attempts.record(attempt)
            incoming = outgoing = None
            failure = None
            proposal = None
            cancelled = False
            try:
                reply = asyncio.run(self.adapter.complete(provider, credential, payload,
                                                          deadline - monotonic(), cancellation))
                incoming, outgoing = reply.input_tokens, reply.output_tokens
                proposal = decode(reply.content)
            except Cancelled:
                cancelled = True
            except StateError as error:
                failure = error.code
            except (ValueError, TypeError, UnicodeError):
                failure = 'invalid_model_output'
            except Exception:
                failure = 'model_unavailable'
            data = attempt.model_dump(mode='json')
            data.update(ended_at=now(), outcome='cancelled' if cancelled else
                'timeout' if failure == 'model_timeout' else 'failed' if failure else 'succeeded',
                input_tokens=incoming, output_tokens=outgoing,
                usage_status='known' if incoming is not None and outgoing is not None else 'unknown',
                error=safe_error(failure, job_id=job_id, stage='understanding').model_dump(mode='json')
                      if failure else None)
            attempts.record(ModelAttempt.model_validate(data))
            if cancelled:
                raise Cancelled()
            if failure is None:
                return proposal
            if failure != 'invalid_model_output' or ordinal == self.settings.max_attempts:
                raise StateError(failure)
        raise StateError('invalid_model_output')
