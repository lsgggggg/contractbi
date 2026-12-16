"""A bounded management transport deadline; independent of contract DTO payloads."""
import math
from .errors import RuntimeFailure

DEFAULT_TIMEOUT_SECONDS = 5
MAX_TIMEOUT_SECONDS = 120
PARENT_GRACE_SECONDS = 2

def bounded_timeout(value):
    if type(value) not in (int, float) or not 0 < value <= MAX_TIMEOUT_SECONDS or not math.isfinite(value):
        raise RuntimeFailure('invalid_contract', 3)
    return float(value)
