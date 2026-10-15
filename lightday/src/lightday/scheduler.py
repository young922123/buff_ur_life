"""智慧流動排程：把彈性任務分配到接下來幾天，避開固定行程，並排進空檔時段。"""

from dataclasses import dataclass, field
from datetime import date, timedelta

WEEKDAY_CN = "一二三四五六日"
LIGHT_DAY_MINUTES = 30  # 有晚上固定行程的「輕量日」總共只排這麼多
LIGHT_TASK_MAX = 15  # 輕量日只排這麼短的小任務
DAY_START = 8 * 60  # 自動排時段的範圍
DAY_END = 22 * 60
BUFFER = 10  # 行程之間留一點喘息


def fmt_day(d):
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return f"{d.month}/{d.day} ({WEEKDAY_CN[d.weekday()]})"


def to_min(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def to_hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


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


@dataclass
class DayPlan:
    day: date
    light: bool
    max_tasks: int
    max_minutes: int
    used_tasks: int = 0
    used_minutes: int = 0
    groups: set = field(default_factory=set)

    def fits(self, task):
        if task.group and task.group in self.groups:
            return False
        if self.light and task.minutes > LIGHT_TASK_MAX:
            return False
        if self.used_tasks >= self.max_tasks:
            return False
        # A task bigger than a whole day is allowed alone on a normal day
        return self.used_minutes + task.minutes <= self.max_minutes or (
            self.used_tasks == 0 and not self.light
        )

    def place(self, task):
        task.day = self.day.isoformat()
        self.used_tasks += 1
        self.used_minutes += task.minutes
        if task.group:
            self.groups.add(task.group)


@dataclass
class ScheduleResult:
    warnings: list = field(default_factory=list)
    overflow: list = field(default_factory=list)
    light_days: set = field(default_factory=set)


def find_slot(busy, earliest, length):
    """Earliest start >= `earliest` where `length` minutes fit between busy blocks."""
    start = earliest
    for b_start, b_end in sorted(busy):
        if start + length + BUFFER <= b_start:
            break
        start = max(start, b_end + BUFFER)
        start = -(-start // 15) * 15  # round up to a quarter hour
    return start if start + length <= DAY_END else None


def schedule(
    tasks, today, max_per_day=3, day_minutes=180, horizon=7, mood="normal", now=None
):
    """Assign a `day` (and a `time` slot) to every unfinished flex task.

    Mutates the tasks. `now` is minutes since midnight; nothing is put before it today.
    """
    result = ScheduleResult()
    days = [today + timedelta(days=i) for i in range(horizon)]
    fixed = [t for t in tasks if t.kind == "fixed"]
    events_by_day = {d: [t for t in fixed if occurs_on(t, d)] for d in days}

    plans = []
    for d in days:
        events = events_by_day[d]
        busy = sum(t.minutes for t in events)
        light = busy >= 360 or any(t.time and to_min(t.time) >= 17 * 60 for t in events)
        # 上課等固定行程只佔掉時段，不吃掉每天的讀書預算（除非空檔真的不夠）
        free = DAY_END - DAY_START - busy
        max_tasks, max_minutes = max_per_day, max(min(day_minutes, free), 0)
        if light:
            max_minutes = min(max_minutes, LIGHT_DAY_MINUTES)
            result.light_days.add(d.isoformat())
        if d == today and mood == "tired":  # 情緒調節閥：今天好累就減量
            max_tasks = max(1, max_per_day - 1)
            max_minutes //= 2
        plans.append(DayPlan(d, light, max_tasks, max_minutes))

    by_iso = {p.day.isoformat(): p for p in plans}
    # Finished tasks keep their day and still count toward that day's load
    for t in tasks:
        if t.kind == "flex" and t.done and t.day in by_iso:
            by_iso[t.day].place(t)

    pending = [t for t in tasks if t.kind == "flex" and not t.done]
    pending.sort(key=lambda t: (
        t.due or "9999",
        t.preferred_day or "9999",
        -t.minutes,
    ))

    for task in pending:
        task.day = task.time = None
        candidates = plans
        if task.due:
            candidates = [p for p in plans if p.day.isoformat() <= task.due] or plans[:1]
        if task.preferred_day in by_iso and by_iso[task.preferred_day].fits(task):
            by_iso[task.preferred_day].place(task)
            continue

        def score(item):
            i, p = item
            s = i * 0.3 + p.used_minutes / max(day_minutes, 1)
            if task.group:  # spread repeated tasks out (不要連續兩天都運動)
                for other in plans:
                    if task.group in other.groups and abs((other.day - p.day).days) == 1:
                        s += 1.0
            return s

        feasible = [(i, p) for i, p in enumerate(candidates) if p.fits(task)]
        if feasible:
            min(feasible, key=score)[1].place(task)
        elif task.due:
            least = min(candidates, key=lambda p: p.used_minutes)
            least.place(task)
            result.warnings.append(f"「{task.title}」期限很趕，{fmt_day(least.day)} 會超量")
        else:
            result.overflow.append(task)

    if result.overflow:
        result.warnings.append(
            f"這 {horizon} 天排不下 {len(result.overflow)} 件事，考慮刪掉一些或之後再排"
        )

    # 把每天的任務排進固定行程之間的空檔
    for d in days:
        iso = d.isoformat()
        busy = [(to_min(t.time), to_min(t.time) + t.minutes) for t in events_by_day[d] if t.time]
        busy += [
            (to_min(t.time), to_min(t.time) + t.minutes)
            for t in tasks if t.kind == "flex" and t.done and t.day == iso and t.time
        ]
        earliest = DAY_START
        if d == today and now is not None:
            earliest = max(DAY_START, -(-now // 15) * 15)
        for t in pending:
            if t.day != iso:
                continue
            start = find_slot(busy, earliest, t.minutes)
            if start is not None:
                t.time = to_hhmm(start)
                busy.append((start, start + t.minutes))

    # 固定行程撞期
    for d in days:
        events = sorted((t for t in events_by_day[d] if t.time), key=lambda t: t.time)
        for a, b in zip(events, events[1:]):
            if to_min(a.time) + a.minutes > to_min(b.time):
                result.warnings.append(
                    f"⚠ {fmt_day(d)} {a.time}「{a.title}」和 {b.time}「{b.title}」時間重疊"
                )
    return result
