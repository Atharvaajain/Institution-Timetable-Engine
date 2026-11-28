"""Pure-Python timetable engine: clock-minute time grid, shared validator, preflight and CP-SAT solver."""

from .domain import (  # noqa: F401
                     HARD,
                     INCOMPLETE,
                     SOFT,
                     ElectiveGroup,
                     Faculty,
                     Group,
                     Interval,
                     Placement,
                     Problem,
                     Requirement,
                     Room,
                     Session,
                     Weights,
)
from .preflight import PreflightReport, preflight  # noqa: F401
from .timegrid import Break, Shift  # noqa: F401
from .validator import Report, Violation, validate  # noqa: F401
