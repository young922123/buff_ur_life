"""Tests for the AI planner glue (no network: Claude's reply is faked)."""

import asyncio
import json
from datetime import date, datetime
from types import SimpleNamespace

from buff_ur_life import assets
from buff_ur_life.ai import PLAN_SCHEMA, apply_plan, build_request, relevant_tasks
from buff_ur_life.app import BuffUrLife
from buff_ur_life.calendar_view import MonthView
from buff_ur_life.models import Task
from buff_ur_life.scheduler import items_on, subtitle
from buff_ur_life.storage import DEFAULT_SETTINGS, Store
from buff_ur_life.widgets import (
    TaskCard, _align_image_visible_bounds, _fit_image_rect,
)

TODAY = date(2026, 11, 5)  # a Thursday


def test_legacy_achi_setting_uses_tuxedo_pet(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"settings": {"pet": "阿奇"}}), encoding="utf-8")

    store = Store(path)

    assert store.settings["pet"] == "賓士貓"


def test_removed_pet_setting_falls_back_to_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"settings": {"pet": "灰白貓"}}), encoding="utf-8")

    assert Store(path).settings["pet"] == assets.DEFAULT_PET


def test_settings_offer_cat_and_dog_with_their_own_animations():
    assert assets.available_pets() == ["賓士貓", "邊境牧羊犬"]
    assert assets.species("邊境牧羊犬") == "dog"
    for pet_name in assets.available_pets():
        info, roll = assets.roll_info(pet_name)
        assert roll and all(p.exists() for p in roll)
        assert {"frames", "rest", "home"} <= set(info)
        for facing in ("left", "right"):
            assert assets.move_frame_paths(facing, pet_name)
    dog_hop = assets.move_frame_paths("right", "邊境牧羊犬")
    assert all("pets/dog/hop" in p.as_posix() for p in dog_hop)


def test_task_card_check_hit_area_does_not_open_editor():
    task = Task("整理書桌")
    checked, opened = [], []
    card = TaskCard.__new__(TaskCard)
    card.size = (320, 78)
    card.task = task
    card.on_check = checked.append
    card.on_open = opened.append

    card.press(280, 39)
    card.press(250, 39)
    card.press(310, 39)

    assert checked == [task]
    assert opened == [task, task]


def test_month_task_chip_opens_task_detail():
    day = date(2026, 11, 19)
    task = Task("行程", day=day.isoformat())
    view = MonthView.__new__(MonthView)
    view.weeks = [[day]]
    view.hits = [(10, 50, 100, 74, day, task)]
    view.month = day.replace(day=1)
    view.selected = day
    view.on_select_calls = []
    view.on_task_calls = []
    view.on_select = view.on_select_calls.append
    view.on_task_select = view.on_task_calls.append
    view.redraw = lambda: None

    view.press(20, 60)

    assert view.on_select_calls == [day]
    assert view.on_task_calls == [task]


def test_pet_normal_and_pat_visible_artwork_aligns():
    normal_name, happy_name = assets.PETS["賓士貓"]["normal"], assets.PETS["賓士貓"]["happy"]
    normal_bounds = assets.PET_VISIBLE_BOUNDS[normal_name]
    happy_bounds = assets.PET_VISIBLE_BOUNDS[happy_name]
    normal_x, normal_y, normal_w, normal_h = _fit_image_rect(
        (715, 758), 12, 4, 160, 136
    )
    left, top, right, bottom = normal_bounds
    target_bounds = (
        normal_x + left * normal_w,
        normal_y + top * normal_h,
        (right - left) * normal_w,
        (bottom - top) * normal_h,
    )
    happy_x, happy_y, happy_w, happy_h = _align_image_visible_bounds(
        happy_bounds, target_bounds
    )
    left, top, right, bottom = happy_bounds
    aligned_happy_bounds = (
        happy_x + left * happy_w,
        happy_y + top * happy_h,
        (right - left) * happy_w,
        (bottom - top) * happy_h,
    )

    assert all(abs(actual - expected) < 1e-9
               for actual, expected in zip(aligned_happy_bounds, target_bounds))


def test_ai_dump_stays_a_draft_until_confirmed(monkeypatch):
    existing = Task("既有任務", id="existing")
    response = {
        "new_tasks": [
            {"title": "AI 任務", "kind": "flex", "minutes": 30, "priority": "normal",
             "note": "", "day": "2026-11-20", "time": "10:00", "due": None,
             "due_time": None, "weekly": False},
        ],
        "schedule": [{"id": "existing", "day": "2026-11-21", "time": "09:00"}],
        "warnings": [],
        "pet_message": "加油！",
    }
    monkeypatch.setattr("buff_ur_life.app.make_plan", lambda *args: response)
    saved = []
    app = BuffUrLife.__new__(BuffUrLife)
    app.store = SimpleNamespace(
        settings=dict(DEFAULT_SETTINGS), moods={}, tasks=[existing], pet_message={},
        save=lambda: saved.append(True),
    )
    app.busy = False
    app.pending_plan = None
    app.pending_existing_tasks = []
    app.pending_original_tasks = []
    app.pending_existing_ids = set()
    app.pending_dump = ""
    app.last_new = []
    app.plan_warnings = []
    app.status = lambda text: None
    app.pet_view = SimpleNamespace(show=lambda message, state: None)
    app.refresh = lambda: None

    plan = asyncio.run(app.run_ai("新增任務", defer=True))

    assert len(plan.new_tasks) == 1
    assert app.store.tasks == [existing]
    assert (existing.day, existing.time) == (None, None)
    assert not saved

    plan.new_tasks[0].title = "使用者修改後"
    app.confirm_pending_plan()

    assert existing.day == "2026-11-21"
    assert app.store.tasks[1].title == "使用者修改後"
    assert app.store.pet_message["text"] == "加油！"
    assert saved == [True]


def test_schema_is_strict():
    """Structured outputs need every object closed and every property required."""
    def walk(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for child in node["properties"].values():
                walk(child)
        if node.get("type") == "array":
            walk(node["items"])

    walk(PLAN_SCHEMA)


def test_request_contains_dump_and_preferences():
    existing = [Task("程設作業", id="abc", due="2026-11-09")]
    payload = json.loads(build_request(
        "週日前交離散作業", existing, DEFAULT_SETTINGS, TODAY, datetime(2026, 11, 5, 14, 5),
        "tired",
    ))
    assert payload["brain_dump"] == "週日前交離散作業"
    assert payload["now"] == "14:30"  # rounded up to the next half hour
    assert payload["mood"] == "tired"
    assert payload["horizon_end"] == "2026-11-19"
    assert payload["existing_tasks"][0]["id"] == "abc"


def test_relevant_tasks_skips_old_and_far_items():
    weekly = Task("離散數學", kind="fixed", day="2026-09-07", time="10:00", weekly=True)
    old_exam = Task("期中考", kind="fixed", day="2026-10-01", time="09:00")
    old_done = Task("舊作業", done=True, day="2026-10-01")
    pending = Task("讀英文", day="2026-10-01")  # overdue -> must be rescheduled
    kept = relevant_tasks([weekly, old_exam, old_done, pending], TODAY)
    assert kept == [weekly, pending]


def test_apply_plan_collects_deletions_without_removing():
    club = Task("社團", kind="fixed", id="club", day="2026-11-06", time="18:30")
    milk = Task("買牛奶", id="milk")
    keep = Task("程設作業", id="keep")
    reply = {
        "new_tasks": [],
        "schedule": [
            {"id": "milk", "day": "2026-11-07", "time": "10:00"},  # deleted: not scheduled
            {"id": "keep", "day": "2026-11-07", "time": "11:00"},
        ],
        "delete": [
            {"id": "club", "reason": "社團取消了"},
            {"id": "milk", "reason": "不用買了"},
            {"id": "milk", "reason": "重複"},  # the same one twice counts once
            {"id": "missing", "reason": "不存在的"},  # unknown ids are ignored
        ],
        "warnings": [],
        "pet_message": "",
    }
    tasks = [club, milk, keep]
    plan = apply_plan(reply, tasks, TODAY)

    assert [(t.id, r) for t, r in plan.deletions] == [("club", "社團取消了"), ("milk", "不用買了")]
    assert tasks == [club, milk, keep]  # nothing removed until the user confirms
    assert milk.day is None and keep.day == "2026-11-07"
    assert milk not in plan.unscheduled  # going away, so not "couldn't be scheduled"


def test_apply_plan_creates_and_schedules():
    old = Task("程設作業", id="abc")
    pinned = Task("看牙醫準備", id="pin", day="2026-11-06", time="09:00", pinned=True)
    reply = {
        "new_tasks": [
            {"title": "離散數學作業", "kind": "flex", "minutes": 120, "priority": "high",
             "note": "重要！週日23:59截止", "day": "2026-11-06", "time": "14:00",
             "due": "2026-11-08", "due_time": "23:59", "weekly": False},
            {"title": "上機考", "kind": "fixed", "minutes": 120, "priority": "high",
             "note": "", "day": "2026-11-03", "time": "10:00", "due": None,
             "due_time": None, "weekly": True},
            {"title": "整理書桌", "kind": "flex", "minutes": 30, "priority": "weird",
             "note": "較不緊急", "day": "2027-01-01", "time": "25:00", "due": None,
             "due_time": None, "weekly": True},
        ],
        "schedule": [
            {"id": "abc", "day": "2026-11-07", "time": "10:30"},
            {"id": "pin", "day": "2026-11-10", "time": "10:00"},
            {"id": "missing", "day": "2026-11-07", "time": "10:30"},
        ],
        "warnings": ["整理書桌這兩週排不下"],
        "pet_message": "加油喵！",
    }
    tasks = [old, pinned]
    plan = apply_plan(reply, tasks, TODAY)

    assert (old.day, old.time) == ("2026-11-07", "10:30")
    assert (pinned.day, pinned.time) == ("2026-11-06", "09:00")  # pinned: AI can't move it

    hw, exam, desk = plan.new_tasks
    assert (hw.priority, hw.due, hw.due_time, hw.day) == ("high", "2026-11-08", "23:59", "2026-11-06")
    assert exam.kind == "fixed" and exam.weekly
    # Out-of-range day and a bogus time are dropped; flex can't be weekly
    assert (desk.day, desk.time, desk.priority, desk.weekly) == (None, None, "normal", False)
    assert plan.unscheduled == [desk]
    assert plan.pet_message == "加油喵！"

    # The weekly exam shows up every Tuesday
    assert exam in items_on(tasks + plan.new_tasks, date(2026, 11, 10))


def test_subtitle():
    t = Task("程設作業", due="2026-11-06", due_time="23:59")
    assert subtitle(t, TODAY) == "明日23:59截止"
    t.note, t.time = "普通，下週一截止", "14:00"
    assert subtitle(t, TODAY) == "14:00 · 普通，下週一截止"


def test_only_shared_fixed_events_go_to_friends():
    from buff_ur_life.social import schedule_for_sharing

    tasks = [
        Task("期末考", kind="fixed", day="2026-11-06", time="10:00"),
        Task("看醫生", kind="fixed", day="2026-11-07", time="09:00", shared=False),
        Task("寫報告", day="2026-11-06", time="14:00"),  # a task: never shared
        Task("社團", kind="fixed", day="2026-09-01", time="18:00", weekly=True),
    ]
    shared = schedule_for_sharing(tasks, TODAY)
    assert [i["t"] for i in shared] == ["社團", "期末考"]
    assert all(i["k"] == "fixed" for i in shared)
    # an old data file without the field still shares its events
    old = Task.from_dict({"title": "上機考", "kind": "fixed", "day": "2026-11-08"})
    assert old.shared and [i["t"] for i in schedule_for_sharing([old], TODAY)] == ["上機考"]


def _reminder_app(tasks, **settings):
    app = BuffUrLife.__new__(BuffUrLife)
    app.store = SimpleNamespace(settings=dict(DEFAULT_SETTINGS, **settings), tasks=tasks)
    return app


def test_windows_reminders_come_once_and_survive_sleep():
    tasks = [
        Task("寫報告", day="2026-11-06", time="14:00"),
        Task("做完了", day="2026-11-06", time="14:00", done=True),
        Task("離散課", kind="fixed", day="2026-10-30", time="14:00", weekly=True),
        Task("沒有時間", day="2026-11-06"),
        Task("跨夜", day="2026-11-07", time="00:05"),
    ]
    app = _reminder_app(tasks, remind_on=True, remind_time="21:00")
    at = lambda *hm, day=6: datetime(2026, 11, day, *hm)

    (title, text), = app.due_notifications(at(13, 59, 58), at(14, 0, 3))
    assert title == "2 件事的時間到了" and "寫報告" in text and "離散課" in text
    assert "做完了" not in text
    assert app.due_notifications(at(14, 0, 3), at(14, 0, 8)) == []  # not twice
    # the computer slept: 20 minutes late still counts, hours late doesn't
    assert len(app.due_notifications(at(13, 0), at(14, 20))) == 1
    assert app.due_notifications(at(13, 0), at(17, 0)) == []
    # past midnight, and the daily reminder
    assert app.due_notifications(at(23, 58), at(0, 6, day=7))[0][0] == "跨夜"
    assert "提醒你" in app.due_notifications(at(20, 59, 58), at(21, 0, 2))[0][0]


def test_windows_reminder_switches():
    tasks = [Task("寫報告", day="2026-11-06", time="21:00")]
    span = datetime(2026, 11, 6, 20, 59), datetime(2026, 11, 6, 21, 0)
    assert _reminder_app(tasks, notify_tasks=False).due_notifications(*span) == []
    assert len(_reminder_app(tasks).due_notifications(*span)) == 1
    assert len(_reminder_app(tasks, remind_on=True).due_notifications(*span)) == 2


def test_android_widget_data_and_toggles(monkeypatch):
    from buff_ur_life import android_widgets, theme

    tasks = [
        Task("寫報告", id="a", day=TODAY.isoformat(), time="14:00", minutes=60, priority="high"),
        Task("洗衣服", id="b", day=TODAY.isoformat(), done=True),
        Task("還沒排", id="c"),
        Task("離散課", id="w", kind="fixed", day=TODAY.isoformat(), time="10:00", weekly=True),
    ]
    data = android_widgets.widget_data(tasks, TODAY, theme.get("草木絮語"))
    assert [(x["title"], x["done"], x["sub"]) for x in data["tasks"]] == [
        ("寫報告", False, "14:00 · 60 分鐘"), ("洗衣服", True, "30 分鐘")]
    assert len(data["events"]) == 2  # this week's and next week's class
    assert all(-(2 ** 31) <= x["dot"] < 0 for x in data["tasks"])  # an opaque Java colour int

    # checked off on the widget: a done, b un-done; "gone" was deleted meanwhile
    monkeypatch.setattr(android_widgets, "take_toggles",
                        lambda: {"a": True, "b": False, "gone": True})
    saves = []
    app = BuffUrLife.__new__(BuffUrLife)
    app.store = SimpleNamespace(settings=dict(DEFAULT_SETTINGS), tasks=tasks, affection=0,
                                pet_message={}, save=lambda: saves.append(1))
    app.take_widget_toggles(built=False)
    assert (tasks[0].done, tasks[1].done, app.store.affection, len(saves)) == (True, False, 1, 1)
