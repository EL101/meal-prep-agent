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
    """Split the 7 days starting `week_start` (a Sunday) by cook day.

    Days before the first cook day are covered by the last cook day's batch, since that food
    is carried over from the week before.
    """
    week = [week_start + timedelta(days=i) for i in range(7)]
    cook_dates = sorted(d for d in week if d.weekday() in {_WEEKDAY_INDEX[c] for c in cook_days})
    windows: list[CookWindow] = []
    for i, cook_date in enumerate(cook_dates):
        end = cook_dates[i + 1] if i + 1 < len(cook_dates) else week_start + timedelta(days=7)
        windows.append(CookWindow(cook_date, tuple(d for d in week if cook_date <= d < end)))
    leading = tuple(d for d in week if d < cook_dates[0])
    if leading:
        last = windows[-1]
        windows[-1] = CookWindow(last.cook_day, leading + last.days)
    return windows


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
