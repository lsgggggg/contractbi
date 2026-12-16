"""Budget derives from logical attempts, with unknown usage kept unknown."""
from collections.abc import Callable
from openbi.domain.contracts import BudgetReceipt, ModelAttempt

AttemptSink = Callable[[ModelAttempt, BudgetReceipt], None]


def budget(attempts: list[ModelAttempt], reserved: int) -> BudgetReceipt:
    if not attempts:
        return BudgetReceipt(attempts_reserved=reserved, attempts_used=0,
            input_tokens=None, output_tokens=None, usage_status='not_called')
    known = all(a.usage_status == 'known' for a in attempts)
    return BudgetReceipt(attempts_reserved=reserved, attempts_used=len(attempts),
        input_tokens=sum(a.input_tokens for a in attempts) if known else None,
        output_tokens=sum(a.output_tokens for a in attempts) if known else None,
        usage_status='known' if known else 'unknown')


class Attempts:
    def __init__(self, reserved: int, sink: AttemptSink):
        self.reserved, self.sink = reserved, sink
        self.values: list[ModelAttempt] = []

    def record(self, attempt: ModelAttempt) -> None:
        previous = next((i for i, a in enumerate(self.values) if a.attempt_id == attempt.attempt_id), None)
        if previous is None:
            self.values.append(attempt)
        else:
            self.values[previous] = attempt
        self.sink(attempt, budget(self.values, self.reserved))
