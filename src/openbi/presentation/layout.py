"""Deterministic twelve-column layout; no persistence or query operations."""
from pydantic import ValidationError

from openbi.domain.contracts import Display, ServiceResult
from openbi.domain.contracts.auxiliary import Ok, Err
from openbi.domain.contracts.common import ErrorInfo, SafeContext
from openbi.domain.contracts.roots import Grid, Widget


def default_grid(display: Display) -> Grid:
    return Grid(x=0, y=0, w=12, h=2 if display == 'number' else 4)


def validate_layout(widgets: list[Widget]) -> ServiceResult[bool]:
    """Touching edges are legal; overlap, overflow and invalid DTOs are refused."""
    try:
        checked = [Widget.model_validate(w.model_dump(mode='json')) for w in widgets]
        if not 1 <= len(checked) <= 4 or len({w.widget_id for w in checked}) != len(checked):
            raise ValueError('widget cardinality')
        rectangles: list[Grid] = []
        for widget in checked:
            g = widget.grid
            if g.x + g.w > 12:
                raise ValueError('grid overflow')
            for other in rectangles:
                if not (g.x + g.w <= other.x or other.x + other.w <= g.x
                        or g.y + g.h <= other.y or other.y + other.h <= g.y):
                    raise ValueError('grid overlap')
            rectangles.append(g)
        return Ok[bool](kind='ok', value=True)
    except (ValidationError, ValueError, TypeError, AttributeError):
        return Err(kind='error', error=ErrorInfo(
            code='invalid_bindings', retryable=False, message_key='presentation.invalid_bindings',
            safe_context=SafeContext(stage='presentation')))
