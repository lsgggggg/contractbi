"""Safe internal exceptions: exception text never crosses an HTTP boundary."""
from functools import wraps
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from openbi.domain.contracts import Err, ErrorInfo, SafeContext
from openbi.domain.errors import ERROR_CODES

class StateError(Exception):
    def __init__(self, code, *, object_lookup=False):
        if code not in ERROR_CODES:
            code = 'invalid_contract'
        self.code = code
        self.object_lookup = object_lookup
        super().__init__(code)

def info(code):
    return ErrorInfo(code=code, retryable=code in {'storage_unavailable','version_conflict','run_binding_conflict'},
                     message_key=code, safe_context=SafeContext())

def service(method):
    @wraps(method)
    def call(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except StateError as error:
            return Err(kind='error', error=info(error.code))
        except (OSError, SQLAlchemyError):
            return Err(kind='error', error=info('storage_unavailable'))
        except (ValueError, ValidationError) as error:
            prefix = str(error).split(':',1)[0]
            return Err(kind='error', error=info(prefix if prefix in ERROR_CODES else 'invalid_contract'))
    return call
