"""Clock-minute time model.

All times are minutes since local midnight; weekdays are ISO numbers 1 (Mon) .. 7 (Sun).
Shifts are never assumed to be aligned: every comparison is done on clock minutes.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

MINUTES_PER_DAY = 1440
DAY_NAMES = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}


def overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """Half-open interval overlap: touching intervals (08:50 end / 08:50 start) do not overlap."""
    return a_start < b_end and b_start < a_end


def fmt(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def parse_hhmm(value: str) -> int:
    hours, minutes = value.split(":")[:2]
    return int(hours) * 60 + int(minutes)


def label(day: int, start: int, end: int) -> str:
    return f"{DAY_NAMES.get(day, day)} {fmt(start)}-{fmt(end)}"


@dataclass(frozen=True)
class Break:
    after_period: int
    minutes: int
    label: str = "Break"


@dataclass(frozen=True)
class Shift:
    id: str
    name: str
    start_min: int
    period_minutes: int
    periods_per_day: int
    working_days: tuple[int, ...]
    breaks: tuple[Break, ...] = ()
    day_periods: tuple[tuple[int, int], ...] = ()  # per-weekday override of periods_per_day

    def periods_on(self, day: int) -> int:
        if day not in self.working_days:
            return 0
        return dict(self.day_periods).get(day, self.periods_per_day)


@dataclass(frozen=True)
class Period:
    day: int
    index: int  # 1-based
    start: int
    end: int


@dataclass(frozen=True)
class Block:
    """A run of `period_count` back-to-back periods (never crossing a break)."""

    day: int
    start: int
    end: int
    first_period: int
    period_count: int

    @property
    def key(self) -> tuple[int, int, int]:
        return (self.day, self.start, self.end)


def shift_errors(shift: Shift) -> list[str]:
    errors = []
    if shift.period_minutes <= 0:
        errors.append("Period duration must be positive.")
    if shift.periods_per_day <= 0:
        errors.append("Periods per day must be positive.")
    if not shift.working_days or any(d not in DAY_NAMES for d in shift.working_days):
        errors.append("Working days must be a non-empty subset of 1..7.")
    if not 0 <= shift.start_min < MINUTES_PER_DAY:
        errors.append("Start time must be within the day.")
    for b in shift.breaks:
        if b.minutes <= 0:
            errors.append(f"Break '{b.label}' must have a positive duration.")
        if not 1 <= b.after_period < shift.periods_per_day:
            errors.append(f"Break '{b.label}' must come after a period between 1 and {shift.periods_per_day - 1}.")
    if len({b.after_period for b in shift.breaks}) != len(shift.breaks):
        errors.append("Only one break may follow a given period.")
    for day, count in shift.day_periods:
        if count < 0 or count > 24:
            errors.append(f"Invalid period count override for {DAY_NAMES.get(day, day)}.")
    if not errors:
        for day in shift.working_days:
            periods = periods_for_day(shift, day)
            if periods and periods[-1].end > MINUTES_PER_DAY:
                errors.append(f"{DAY_NAMES[day]} schedule runs past midnight.")
    return errors


@lru_cache(maxsize=4096)
def periods_for_day(shift: Shift, day: int) -> tuple[Period, ...]:
    count = shift.periods_on(day)
    breaks = {b.after_period: b.minutes for b in shift.breaks}
    t = shift.start_min
    result = []
    for index in range(1, count + 1):
        result.append(Period(day, index, t, t + shift.period_minutes))
        t += shift.period_minutes
        if index < count:
            t += breaks.get(index, 0)
    return tuple(result)


def week_periods(shift: Shift) -> dict[int, tuple[Period, ...]]:
    return {day: periods_for_day(shift, day) for day in sorted(shift.working_days)}


@lru_cache(maxsize=4096)
def blocks(shift: Shift, length: int) -> tuple[Block, ...]:
    """All valid placements of `length` consecutive periods with no break inside."""
    result = []
    for day in sorted(shift.working_days):
        periods = periods_for_day(shift, day)
        for i in range(len(periods) - length + 1):
            run = periods[i : i + length]
            if all(run[j + 1].start == run[j].end for j in range(len(run) - 1)):
                result.append(Block(day, run[0].start, run[-1].end, run[0].index, length))
    return tuple(result)


def describe(shift: Shift) -> list[dict]:
    """Computed timetable of a shift (periods and breaks with clock times) for display."""
    names = {b.after_period: b.label for b in shift.breaks}
    days = []
    for day, periods in week_periods(shift).items():
        slots = []
        for i, p in enumerate(periods):
            slots.append({"kind": "PERIOD", "index": p.index, "start": p.start, "end": p.end,
                          "label": f"P{p.index}", "start_text": fmt(p.start), "end_text": fmt(p.end)})
            if i + 1 < len(periods) and periods[i + 1].start > p.end:
                slots.append({"kind": "BREAK", "index": None, "start": p.end, "end": periods[i + 1].start,
                              "label": names.get(p.index, "Break"), "start_text": fmt(p.end),
                              "end_text": fmt(periods[i + 1].start)})
        days.append({"day": day, "day_name": DAY_NAMES[day], "slots": slots})
    return days
