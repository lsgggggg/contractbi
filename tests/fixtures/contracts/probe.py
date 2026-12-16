"""Route B's only source object. Schemas/TypeScript are generated, not edited."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from .probe_common import MISSING, StrictDTO, optional_not_null, strict_pattern

ID = Annotated[str, strict_pattern(r"^[a-z][a-z0-9_-]{0,63}$")]
DecimalText = Annotated[str, strict_pattern(r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")]
PositiveInt = Annotated[int, Field(ge=1, le=9007199254740991)]


class SumOperation(StrictDTO):
    op: Literal["sum"]
    field_id: str


class PeriodEndOperation(StrictDTO):
    op: Literal["period_end"]
    field_id: str
    day: date


class ProbeContract(StrictDTO):
    schema_version: Literal["openbi/probe/v1"]
    kind: Literal["flow", "snapshot"]
    note: optional_not_null(str) = MISSING
    evidence: str | None
    operation: Annotated[SumOperation | PeriodEndOperation, Field(discriminator="op")]
    version: PositiveInt
    probe_id: ID
    amount: DecimalText


def export_schema(mode="validation"):
    schema = ProbeContract.model_json_schema(mode=mode)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "urn:openbi:spike:probe:source-b:v1",
        **schema,
    }
