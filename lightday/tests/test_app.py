from datetime import date, timedelta

from lightday.brain import parse_dump
from lightday.scheduler import schedule

# A Thursday
TODAY = date(2026, 10, 15)
DUMP = "這週要讀微積分第三章、寫通識報告、買洗髮精、運動三次、週三晚上跟朋友吃飯"


def test_parse_brain_dump():
    tasks = parse_dump(DUMP, TODAY)
    titles = [t.title for t in tasks]
    assert titles == [
        "讀微積分第三章",
        "寫通識報告",
        "買洗髮精",
        "運動 (1/3)",
        "運動 (2/3)",
        "運動 (3/3)",
        "跟朋友吃飯",
    ]
    dinner = tasks[-1]
    assert dinner.kind == "fixed"
    assert dinner.day == "2026-10-21"  # next Wednesday
    assert dinner.time == "18:30"
    assert tasks[2].minutes == 15 and tasks[2].category == "errand"


def test_parse_times_and_deadlines():
    meet, report = parse_dump("明天下午3點半開會\n週五前交報告", TODAY)
    assert (meet.kind, meet.day, meet.time) == ("fixed", "2026-10-16", "15:30")
    assert report.kind == "flex" and report.due == "2026-10-16"


def test_schedule_limits_and_light_day():
    tasks = parse_dump(DUMP, TODAY)
    result = schedule(tasks, TODAY, max_per_day=3)
    flex = [t for t in tasks if t.kind == "flex"]
    assert all(t.day for t in flex)
    for day in {t.day for t in flex}:
        assert sum(t.day == day for t in flex) <= 3
    # Wednesday has dinner -> light day, only small tasks
    assert "2026-10-21" in result.light_days
    assert all(t.minutes <= 15 for t in flex if t.day == "2026-10-21")
    # Repeated exercise never lands twice on the same day
    workouts = [t.day for t in flex if t.group]
    assert len(set(workouts)) == 3


def test_tired_mood_reduces_today():
    tasks = parse_dump("買牙膏、買衛生紙、繳電費、寄包裹", TODAY)
    schedule(tasks, TODAY, max_per_day=3, mood="tired")
    assert sum(t.day == TODAY.isoformat() for t in tasks) == 2


def test_fixed_conflict_warning():
    tasks = parse_dump("週五晚上7點聚餐、週五晚上7:30上課", TODAY)
    result = schedule(tasks, TODAY)
    assert any("重疊" in w for w in result.warnings)


def test_unfinished_tasks_roll_over():
    tasks = parse_dump("讀英文", TODAY)
    tasks[0].day = "2026-10-10"  # left over from last week
    schedule(tasks, TODAY)
    assert tasks[0].day >= TODAY.isoformat()


def test_weekly_class_with_time_range():
    (cls,) = parse_dump("每週一10點到12點離散數學", TODAY)
    assert (cls.kind, cls.weekly, cls.title) == ("fixed", True, "離散數學")
    assert (cls.day, cls.time, cls.minutes) == ("2026-10-12", "10:00", 120)
    (phys,) = parse_dump("每週二8:00-10:00普通物理", TODAY)
    assert (phys.time, phys.minutes, phys.title) == ("08:00", 120, "普通物理")


def test_explicit_date():
    (t,) = parse_dump("10/16 14:00 看牙醫", TODAY)
    assert (t.kind, t.day, t.time) == ("fixed", "2026-10-16", "14:00")


def test_flex_tasks_get_time_slots_around_classes():
    from lightday.scheduler import items_on, to_min

    tasks = parse_dump("每週四9點到12點微積分、讀英文、寫報告、買牙膏", TODAY)
    schedule(tasks, TODAY, now=8 * 60)
    assert all(t.time for t in tasks)
    for offset in range(7):
        day = items_on(tasks, TODAY + timedelta(days=offset))
        spans = sorted((to_min(t.time), to_min(t.time) + t.minutes) for t in day)
        for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
            assert e1 <= s2  # nothing overlaps the class or each other
