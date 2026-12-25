"""Business-time arithmetic. Pure functions, no database.

A calendar of None counts every hour. Otherwise only the opening intervals count, in the
calendar's own time zone, so daylight saving changes are handled by real local times.
"""
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MAX_DAYS = 3660


@dataclass(frozen=True)
class Calendar:
    timezone: str
    intervals: dict[int, tuple[tuple[time, time], ...]]  # weekday (0 is Monday) -> opening times
    holidays: frozenset[date] = field(default_factory=frozenset)

    def windows(self, start: datetime) -> Iterator[tuple[datetime, datetime]]:
        """Opening windows in UTC, from the local day of `start` onwards."""
        tz = ZoneInfo(self.timezone)
        day = start.astimezone(tz).date()
        for i in range(MAX_DAYS):
            d = day + timedelta(days=i)
            if d in self.holidays:
                continue
            for a, b in sorted(self.intervals.get(d.weekday(), ())):
                yield (datetime.combine(d, a, tz).astimezone(UTC), datetime.combine(d, b, tz).astimezone(UTC))


def add_time(start: datetime, seconds: float, cal: Calendar | None) -> datetime:
    """The moment when `seconds` of counted time have passed since `start`."""
    if cal is None:
        return start + timedelta(seconds=seconds)
    if not any(cal.intervals.values()):
        raise ValueError("The calendar has no opening hours")
    left = seconds
    for a, b in cal.windows(start):
        a = max(a, start)
        if b <= a:
            continue
        span = (b - a).total_seconds()
        if left <= span:
            return a + timedelta(seconds=left)
        left -= span
    raise ValueError("The deadline is too far away for this calendar")


def elapsed(start: datetime, end: datetime, cal: Calendar | None) -> float:
    """Counted seconds between two moments. Never negative."""
    if end <= start:
        return 0.0
    if cal is None:
        return (end - start).total_seconds()
    total = 0.0
    for a, b in cal.windows(start):
        if a >= end:
            break
        total += max(0.0, (min(b, end) - max(a, start)).total_seconds())
    return total
