"""行程頁：月計劃（月曆格子）與週計劃（每天一個區塊）。"""

import calendar
from datetime import date

from . import theme as themes
from .holidays import holiday_on
from .scheduler import WEEKDAY_CN, items_on
from .widgets import Drawn, font

MONTHS_CN = ["一月", "二月", "三月", "四月", "五月", "六月",
             "七月", "八月", "九月", "十月", "十一月", "十二月"]


def darken(color, amount=0.15):
    """'#RRGGBB' -> the same colour, `amount` closer to black."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(c * (1 - amount)):02X}" for c in (r, g, b))


def chip_color(t, task):
    """固定行程的小標籤：重要的用暖色，其他用主題色。"""
    return t["mood_bg"] if task.priority == "high" else t["pill"]


class MonthView(Drawn):
    """月曆：每格日期 + 行程標籤，點日期選取。"""

    HEAD = 46
    CHIP = 24

    def __init__(self, t, get_tasks, on_select, on_task_select=None):
        super().__init__(t, height=560)
        self.get_tasks, self.on_select = get_tasks, on_select
        self.on_task_select = on_task_select
        self.selected = date.today()
        self.month = self.selected.replace(day=1)
        self.weeks = []
        self.hits = []

    @property
    def title(self):
        return f"{MONTHS_CN[self.month.month - 1]} {self.month.year}"

    def shift(self, months):
        index = self.month.year * 12 + self.month.month - 1 + months
        self.month = date(index // 12, index % 12 + 1, 1)
        self.redraw()

    def press(self, x, y):
        if not self.weeks or y < self.HEAD:
            return
        for x0, y0, x1, y1, day, task in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.select_day(day)
                if self.on_task_select is not None:
                    self.on_task_select(task)
                return

        w, h = self.size
        row = int((y - self.HEAD) // ((h - self.HEAD) / len(self.weeks)))
        col = int(x // (w / 7))
        if 0 <= row < len(self.weeks) and 0 <= col < 7:
            self.select_day(self.weeks[row][col])

    def select_day(self, day):
        self.selected = day
        if self.selected.month != self.month.month:
            self.month = self.selected.replace(day=1)
        self.redraw()
        self.on_select(self.selected)

    def paint(self, p, w, h):
        t = self.t
        grid, muted = t["line"], t["sub"]
        today = date.today()
        self.hits = []
        tasks = self.get_tasks()
        self.weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(
            self.month.year, self.month.month
        )
        cw = w / 7
        rh = (h - self.HEAD) / len(self.weeks)
        for i, name in enumerate("日一二三四五六"):
            p.text(name, (i + 0.5) * cw, self.HEAD / 2, muted, font(12), center=True)
            if i:
                p.line(i * cw, 0, i * cw, h, grid)
        for r, week in enumerate(self.weeks):
            y = self.HEAD + r * rh
            p.line(0, y, w, y, grid)
            for col, d in enumerate(week):
                x = col * cw
                if d == self.selected and d != today:
                    p.rect(x + 2, y + 2, cw - 4, rh - 4, t["card"], 6)
                cy = y + 18
                if d == today:
                    p.circle(x + cw / 2, cy, 15, t["seg_on"])
                holiday = holiday_on(d)
                num_color = muted if d.month == self.month.month else (
                    "#7A80A8" if t.get("dark") else "#C4C4C4")
                if holiday and d.month == self.month.month:
                    num_color = "#D9534F"
                p.text(str(d.day), x + cw / 2, cy, num_color, font(12), center=True)

                chips = [(holiday, "#F3C6C4", None)] if holiday else []
                for task in items_on(tasks, d):
                    chips.append((("✓" if task.done else "") + task.title,
                                  t["check"] if task.done else chip_color(t, task), task))
                room = int((rh - 36) // (self.CHIP + 3))
                if len(chips) > room > 0:
                    chips = chips[:room - 1] + [
                        (f"+{len(chips) - room + 1}", t["check"], None)
                    ]
                cy = y + 36
                for label, color, task in chips[:max(room, 0)]:
                    p.rect(x + 2, cy, cw - 4, self.CHIP, color, 4)
                    p.text(p.fit(label, cw - 8, font(9)), x + cw / 2, cy + self.CHIP / 2,
                           t["title"] if not t.get("dark") else "#2E3250", font(9), center=True)
                    if task is not None:
                        self.hits.append((x + 2, cy, x + cw - 2, cy + self.CHIP, d, task))
                    cy += self.CHIP + 3


class DayBlock(Drawn):
    """週計劃裡的一天：「星期二  [上機考] [洗衣服]」+ 該天的彈性任務列。"""

    HEAD = 52
    ROW = 52

    def __init__(self, t, day, tasks, on_toggle, on_open, last=False):
        self.items = items_on(tasks, day)
        self.fixed = [x for x in self.items if x.kind == "fixed"]
        self.flex = [x for x in self.items if x.kind == "flex"]
        height = self.HEAD + max(len(self.flex), 0) * self.ROW + (8 if self.flex else 0) + 14
        super().__init__(t, height=height)
        self.day, self.on_toggle, self.on_open, self.last = day, on_toggle, on_open, last
        self.hits = []  # (x0, y0, x1, y1, task, is_check)

    def paint(self, p, w, h):
        t = self.t
        self.hits = []
        today = self.day == date.today()
        label = f"星期{WEEKDAY_CN[self.day.weekday()]}"
        f = font(17, bold=True)
        p.text(label, 6, self.HEAD / 2, t["accent"] if today else t["heading"], f)
        x = 6 + p.width(label, f) + 8
        p.text(f"{self.day.month}/{self.day.day}", x, self.HEAD / 2 + 2, t["sub"], font(10))
        x += 44
        cf = font(11)
        for task in self.fixed:
            text = f"{task.time} {task.title}" if task.time else task.title
            if task.done:
                text = f"✓ {text}"
            cw = p.width(text, cf) + 24
            if x + cw > w - 4:
                p.text(f"+{len(self.fixed) - self.fixed.index(task)}", x, self.HEAD / 2,
                       t["sub"], cf)
                break
            fill = t["check"] if task.done else chip_color(t, task)
            p.rect(x, self.HEAD / 2 - 14, cw, 28, fill, 14)
            p.text(text, x + 12, self.HEAD / 2, t["title"] if not t.get("dark") else "#2E3250",
                   cf)
            self.hits.append((x, 0, x + cw, self.HEAD, task, False))
            x += cw + 8

        y = self.HEAD
        for task in self.flex:
            bx, bw, bh = 6, w - 12, self.ROW - 8
            fill = "#FFFFFF" if not t.get("dark") else t["card"]
            edge = "#CFCFCF" if not t.get("dark") else t["card"]
            strip = themes.dot(t, task)
            if task.done:  # finished rows turn a shade darker
                fill, edge, strip = darken(fill), darken(edge), darken(strip, 0.25)
            p.rect(bx, y, bw, bh, fill)
            p.outline(bx, y, bw, bh, edge, 0)
            p.rect(bx, y, 10, bh, strip)
            ink = t["title"] if t.get("dark") else "#111111"
            color = t["sub"] if task.done else ink
            right = f"{task.time} · {task.minutes}分" if task.time else f"{task.minutes}分"
            rf = font(9)
            rw = p.width(right, rf)
            tf = font(12)
            title = p.fit(task.title, bw - rw - 70, tf)
            p.text(title, bx + 26, y + bh / 2, color, tf)
            if task.done:  # dark strike-through bar over the dimmed title
                p.line(bx + 26, y + bh / 2 + 1, bx + 26 + p.width(title, tf), y + bh / 2 + 1,
                       ink, 1.5)
            p.text(right, bx + bw - 34 - rw, y + bh / 2, t["sub"], rf)
            if task.done:
                p.circle(bx + bw - 16, y + bh / 2, 8, t["accent"])
                p.check(bx + bw - 16, y + bh / 2, 8, t["accent_text"])
            else:
                p.circle(bx + bw - 16, y + bh / 2, 6, "#E9E9E9")
            self.hits.append((bx + bw - 48, y, bx + bw, y + bh, task, True))
            self.hits.append((bx, y, bx + bw - 48, y + bh, task, False))
            y += self.ROW
        if not self.items:
            p.text("沒有安排 ☕", 10, self.HEAD + 2, t["sub"], font(10))
        if not self.last:
            p.line(0, h - 2, w, h - 2, t["line"])

    def press(self, x, y):
        for x0, y0, x1, y1, task, is_check in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                (self.on_toggle if is_check else self.on_open)(task)
                return
