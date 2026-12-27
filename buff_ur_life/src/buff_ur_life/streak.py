"""連續天數（主頁左上角的火焰）：每天完成第一個任務就 +1，一天最多 +1。

`streak` is the store's {"count": days in a row, "day": ISO date of the last +1,
"by": ids of the tasks finished that day, "before": [count, day] without that +1}.
Un-checking all of that day's finished tasks takes the +1 back.
Only tasks count (kind "flex"), not events. A day with tasks of which none got finished
ends the streak; a day without tasks neither adds to it nor ends it.
"""


def _open_tasks(tasks):
    return [x for x in tasks if x.kind == "flex" and x.day and not x.done]


def from_tasks(tasks, today):
    """The streak so far, for data saved before it had a number of its own: worked out from
    the finished tasks' days. {} if there is none."""
    finished, days = {}, set()
    for x in tasks:
        if x.kind == "flex" and x.day and x.day <= today.isoformat():
            days.add(x.day)
            if x.done:
                finished.setdefault(x.day, []).append(x.id)
    counted = []
    for iso in sorted(days, reverse=True):
        if iso in finished:
            counted.append(iso)
        elif iso != today.isoformat():  # (today isn't over yet)
            break
    if not counted:
        return {}
    before = [len(counted) - 1, counted[1] if len(counted) > 1 else None]
    return {"count": len(counted), "day": counted[0], "by": finished[counted[0]],
            "before": before}


def settle(streak, tasks, today):
    """End the streak if a day between the last +1 and `today` was missed.
    (Otherwise changes nothing, so just opening the app is no change to back up.)"""
    if not streak:
        streak.update(from_tasks(tasks, today))
    last = streak.get("day")
    if streak.get("count") and last and any(
            last < x.day < today.isoformat() for x in _open_tasks(tasks)):
        streak["count"] = 0


def credit(streak, tasks, day, task_id):
    """A task was finished on `day` (call before marking it done): +1 if it's the day's
    first. Returns whether it was."""
    settle(streak, tasks, day)
    last, iso = streak.get("day") or "", day.isoformat()
    if last >= iso:
        if last == iso:
            streak.setdefault("by", []).append(task_id)
        return False
    count = streak.get("count", 0)
    streak.update(count=count + 1, day=iso, by=[task_id], before=[count, streak.get("day")])
    return True


def take_back(streak, day, task_id):
    """A task was un-checked on `day`: the day's +1 goes if no other task earned it.
    Returns whether it went. (Un-checking an earlier day's task changes nothing.)"""
    by = streak.get("by", [])
    if streak.get("day") != day.isoformat() or task_id not in by:
        return False
    by.remove(task_id)
    if by:
        return False
    streak["count"], streak["day"] = streak.pop("before", [max(0, streak["count"] - 1), None])
    return True


def lit(streak, tasks, today):
    """Is the flame burning? Yes once today counted, or with nothing (left) to do today."""
    iso = today.isoformat()
    return streak.get("day") == iso or not any(x.day == iso for x in _open_tasks(tasks))
