"""Sanitized action failures; never return raw exception/input values."""
__all__ = ('RuntimeFailure', 'ErrorInfo')

class RuntimeFailure(Exception):
    def __init__(self, code, exit_code=1):
        self.code, self.exit_code = code, exit_code
        super().__init__(code)
    def envelope(self):
        from openbi.domain.contracts import ErrorInfo
        return {'ok':False, 'error':ErrorInfo(code=self.code, retryable=False,
            message_key='runtime.'+self.code, safe_context={}).model_dump(mode='json')}

def __getattr__(name):
    """Keep the existing contract ErrorInfo export lazy for transport-only imports."""
    if name == 'ErrorInfo':
        from openbi.domain.contracts import ErrorInfo
        return ErrorInfo
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
