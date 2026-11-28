"""Pure rules for turning plan inputs into a week's shape. No database, no Claude."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.schemas.plan import Weekday

# Python's date.weekday() numbers Monday 0 .. Sunday 6.
_WEEKDAY_INDEX = {
    Weekday.MON: 0,
    Weekday.TUE: 1,
    Weekday.WED: 2,
    Weekday.THU: 3,
    Weekday.FRI: 4,
    Weekday.SAT: 5,
    Weekday.SUN: 6,
}

MAX_DISHES_PER_SESSION = 4
MAX_DISHES_PER_WEEK = 8
MINUTES_PER_DISH = 40
# Cooked food keeps about this many days in the fridge.
FRIDGE_DAYS = 4


def week_start_on_or_after(day: date) -> date:
    """The next Sunday, or `day` itself if it is a Sunday. Plans are for this week."""
    return day + timedelta(days=(6 - day.weekday()) % 7)


def local_today(tz: str, now: datetime) -> date:
    return now.astimezone(ZoneInfo(tz)).date()


def dishes_per_session(session_minutes: int) -> int:
    """About one dish per 40 minutes of cooking, between 1 and 4."""
    return min(MAX_DISHES_PER_SESSION, max(1, session_minutes // MINUTES_PER_DISH))


@dataclass(frozen=True)
class CookWindow:
    """A cook day and the days its food covers, up to the day before the next cook day."""

    cook_day: date
    days: tuple[date, ...]

    @property
    def needs_freezing(self) -> bool:
        return len(self.days) > FRIDGE_DAYS


def cook_windows(week_start: date, cook_days: list[Weekday]) -> list[CookWindow]:
    """Split the plan's 7 days by cook day.

    The plan's days start on the first cook day of the week starting `week_start` (a Sunday),
    so every meal is cooked before it's eaten, even on a first plan. With Tuesday and Friday,
    the plan runs Tuesday to the next Monday, and the next week's plan picks up on Tuesday.
    """
    wanted = {_WEEKDAY_INDEX[c] for c in cook_days}
    first = next(
        week_start + timedelta(days=i)
        for i in range(7)
        if (week_start + timedelta(days=i)).weekday() in wanted
    )
    days = [first + timedelta(days=i) for i in range(7)]
    cook_dates = [d for d in days if d.weekday() in wanted]
    return [
        CookWindow(
            cook_date,
            tuple(
                d
                for d in days
                if cook_date <= d and (i + 1 == len(cook_dates) or d < cook_dates[i + 1])
            ),
        )
        for i, cook_date in enumerate(cook_dates)
    ]


def unique_dish_counts(
    windows: list[CookWindow], session_minutes: int, meals_per_day: int
) -> list[int]:
    """Dishes to cook in each window: dishes per session, capped at 8 for the week.

    A window never gets more dishes than it has meals. The weekly cap trims the
    longest-covered windows last, so short windows lose dishes first.
    """
    counts = [
        min(dishes_per_session(session_minutes), len(w.days) * meals_per_day) for w in windows
    ]
    while sum(counts) > MAX_DISHES_PER_WEEK:
        # Take one from the window covering the fewest days that still has more than 1.
        i = min(
            (i for i, c in enumerate(counts) if c > 1),
            key=lambda i: (len(windows[i].days), -i),
        )
        counts[i] -= 1
    return counts


def apply_dish_count(
    windows: list[CookWindow], counts: list[int], target: int, meals_per_day: int
) -> list[int]:
    """Spread a dish count set in the preferences ("only 3 unique dishes") over the windows.

    Every window keeps at least one dish and never gets more dishes than meals. Extra dishes
    go to the windows whose dishes would otherwise be eaten most often.
    """
    capacity = [len(w.days) * meals_per_day for w in windows]
    target = max(len(windows), min(target, MAX_DISHES_PER_WEEK, sum(capacity)))
    result = [1] * len(windows)
    while sum(result) < target:
        i = max(
            (i for i in range(len(windows)) if result[i] < capacity[i]),
            key=lambda i: (len(windows[i].days) / result[i], -i),
        )
        result[i] += 1
    return result
