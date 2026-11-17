"""Tests for the AI planner glue (no network: Claude's reply is faked)."""

import json
from datetime import date, datetime

from buff_ur_life.ai import PLAN_SCHEMA, apply_plan, build_request, relevant_tasks
from buff_ur_life.models import Task
from buff_ur_life.scheduler import items_on, subtitle
from buff_ur_life.storage import DEFAULT_SETTINGS

TODAY = date(2026, 11, 5)  # a Thursday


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
