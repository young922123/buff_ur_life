"""日期 / 時間的小工具。真正的排程交給 Claude（見 ai.py）。"""

from datetime import date, datetime, timedelta

WEEKDAY_CN = "一二三四五六日"


def fmt_day(d):
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return f"{d.month}/{d.day} ({WEEKDAY_CN[d.weekday()]})"


def fmt_header(d):
    """2026/11/05 週四"""
    return f"{d.year}/{d.month:02d}/{d.day:02d} 週{WEEKDAY_CN[d.weekday()]}"


def to_min(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def occurs_on(task, d):
    """Does this fixed event happen on date `d`? (handles weekly classes)"""
    if not task.day:
        return False
    if task.weekly:
        start = date.fromisoformat(task.day)
        return d >= start and d.weekday() == start.weekday()
    return task.day == d.isoformat()


def items_on(tasks, d):
    """Everything to show on day `d`, sorted by time (untimed last)."""
    iso = d.isoformat()
    found = [
        t for t in tasks
        if (t.kind == "fixed" and occurs_on(t, d)) or (t.kind == "flex" and t.day == iso)
    ]
    return sorted(found, key=lambda t: (t.time is None, t.time or "", t.kind != "fixed"))


def due_between(tasks, since, now):
    """Today's to-dos and events whose time came after `since`, up to and including `now`
    (datetimes) -- so nothing is missed between two looks, or told twice."""
    due, day = [], since.date()
    while day <= now.date():
        for t in items_on(tasks, day):
            if not t.time or (t.done and t.kind != "fixed"):
                continue
            when = datetime.combine(day, datetime.strptime(t.time, "%H:%M").time())
            if since < when <= now:
                due.append(t)
        day += timedelta(days=1)
    return due


def subtitle(task, today=None):
    """卡片的第二行：時間 + AI 寫的備註。"""
    parts = []
    if task.time:
        parts.append(task.time)
    if task.note:
        parts.append(task.note)
    elif task.due:
        due = date.fromisoformat(task.due)
        if today and due == today:
            when = "今日"
        elif today and (due - today).days == 1:
            when = "明日"
        else:
            when = fmt_day(due)
        parts.append(f"{when}{task.due_time or ''}截止")
    elif task.kind == "flex":
        parts.append(f"{task.minutes} 分鐘")
    if task.weekly:
        parts.append("每週")
    return " · ".join(parts) or ("尚未排入" if task.kind == "flex" else "")
