"""Shared strict JSON DTO rules; optional never means nullable.

The MISSING sentinel is intentionally used once here. It is omitted from both
JSON Schema modes and JSON serialization; explicit JSON null still fails unless
None is in the field's own annotation. Consumers validate JSON at the boundary.
"""
from typing import Union

from pydantic import BaseModel, ConfigDict, Field
from pydantic.experimental.missing_sentinel import MISSING


def optional_not_null(annotation):
    """Return a reusable annotation for an omittable, non-null JSON field."""
    return Union[annotation, MISSING]


def strict_pattern(pattern):
    """Preserve the business regex and reject cross-engine end-anchor escapes."""
    return Field(pattern=pattern, json_schema_extra={"not": {"pattern": r"[\r\n\u2028\u2029]"}})


class StrictDTO(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


__all__ = ["MISSING", "StrictDTO", "optional_not_null", "strict_pattern"]
