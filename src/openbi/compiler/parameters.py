"""Typed positional binding. Values never enter SQL text."""
from datetime import date
from decimal import Decimal
from openbi.domain.contracts import BoundParameter, ParamValue


class Parameters:
    def __init__(self):
        self.values: list[BoundParameter] = []

    def add(self, value: ParamValue, origin: str) -> str:
        self.values.append(BoundParameter(name='p' + str(len(self.values)), value=value, origin=origin))
        return '?'


def bind(parameters):
    return [date.fromisoformat(p.value.value) if p.value.type == 'date' else
            Decimal(p.value.value) if p.value.type == 'decimal' else p.value.value
            for p in parameters]
