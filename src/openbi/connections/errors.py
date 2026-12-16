"""Safe service errors: never expose a driver error, path or raw cell."""
from openbi.domain.contracts import Err, ErrorInfo, ErrorCode, SafeContext


class IngestionError(ValueError):
    def __init__(self, code: ErrorCode, rule: str):
        self.code, self.rule = code, rule
        super().__init__(code + ': ' + rule)


def require(condition: bool, rule: str, code: ErrorCode = 'invalid_contract') -> None:
    if not condition:
        raise IngestionError(code, rule)


def refusal(error: IngestionError) -> Err:
    return Err(kind='error', error=ErrorInfo(code=error.code, retryable=False,
               message_key='onboarding.' + error.code, safe_context=SafeContext(stage='onboarding')))
