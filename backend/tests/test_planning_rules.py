from datetime import date

import pytest

from app.schemas.plan import Weekday
from app.services.planning_rules import (
    cook_windows,
    dishes_per_session,
    unique_dish_counts,
    week_start_on_or_after,
)

SUNDAY = date(2026, 11, 29)


@pytest.mark.parametrize(
    ("minutes", "dishes"),
    [(15, 1), (30, 1), (45, 1), (75, 1), (90, 2), (120, 3), (150, 3), (180, 4)],
)
def test_dishes_per_session(minutes, dishes):
    assert dishes_per_session(minutes) == dishes


def test_week_start_on_or_after():
    saturday, sunday, monday = date(2026, 11, 28), SUNDAY, date(2026, 11, 30)
    assert week_start_on_or_after(saturday) == sunday
    assert week_start_on_or_after(sunday) == sunday
    assert week_start_on_or_after(monday) == date(2026, 12, 6)


def test_sunday_and_wednesday_split_the_week():
    sun, wed = cook_windows(SUNDAY, [Weekday.WED, Weekday.SUN])
    assert sun.cook_day == SUNDAY and len(sun.days) == 3
    assert wed.cook_day == date(2026, 12, 2) and len(wed.days) == 4
    assert not sun.needs_freezing and not wed.needs_freezing


def test_one_cook_day_covers_the_whole_week_and_needs_freezing():
    (window,) = cook_windows(SUNDAY, [Weekday.SUN])
    assert len(window.days) == 7
    assert window.needs_freezing


def test_days_before_the_first_cook_day_belong_to_the_last_window():
    tue, fri = cook_windows(SUNDAY, [Weekday.TUE, Weekday.FRI])
    assert [d.weekday() for d in tue.days] == [1, 2, 3]  # Tue to Thu
    assert [d.weekday() for d in fri.days] == [6, 0, 4, 5]  # Sun, Mon, then Fri, Sat
    assert sum(len(w.days) for w in (tue, fri)) == 7


@pytest.mark.parametrize(
    ("cook_days", "minutes", "meals_per_day", "total"),
    [
        ([Weekday.SUN], 90, 3, 2),
        ([Weekday.SUN, Weekday.WED], 90, 3, 4),
        (list(Weekday)[:5], 90, 3, 8),  # 10 capped at 8
        (list(Weekday), 90, 3, 8),  # 14 capped at 8
        (list(Weekday), 30, 3, 7),  # at least 1 a cook day
        ([Weekday.SUN, Weekday.WED], 180, 3, 8),
        # One meal a day, cooked daily: 1 dish a day, not 4 with 3 left uneaten.
        (list(Weekday), 180, 1, 7),
    ],
)
def test_unique_dish_counts(cook_days, minutes, meals_per_day, total):
    counts = unique_dish_counts(cook_windows(SUNDAY, cook_days), minutes, meals_per_day)
    assert sum(counts) == total
    assert all(c >= 1 for c in counts)
