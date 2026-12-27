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

    def __init__(self, t, get_tasks, on_select, on_task_select=None, color_of=None):
        super().__init__(t, height=560)
        self.get_tasks, self.on_select = get_tasks, on_select
        self.color_of = color_of  # task -> chip colour (the shared calendar: one per person)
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
                if d == self.selected:  # the day shown under the calendar
                    if d != today:
                        p.rect(x + 2, y + 2, cw - 4, rh - 4, t["card"], 6)
                    p.outline(x + 2, y + 2, cw - 4, rh - 4, t["accent"], 6)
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
                    if self.color_of is not None:
                        color = self.color_of(task)
                    else:
                        color = t["check"] if task.is_done(d) else chip_color(t, task)
                    chips.append((("✓" if task.is_done(d) else "") + task.title, color, task))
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
    """週計劃裡的一天：「星期二  [上機考] [洗衣服]  (+)」+ 該天的彈性任務列。

    點右上角的 + （或星期幾那幾個字）可以自己幫這天加任務 / 行程：on_add(day)。

    detail=True（月計劃點某一天時顯示在月曆下面）：固定行程不擠在標題列，
    而是跟彈性任務一樣一列一列列出來，看得到這天的全部內容。
    """

    HEAD = 52
    ROW = 52

    PLUS = 13  # radius of the + button in the header

    def __init__(self, t, day, tasks, on_toggle, on_open, last=False, on_add=None,
                 detail=False):
        self.items = items_on(tasks, day)
        self.detail = detail
        self.fixed = [x for x in self.items if x.kind == "fixed"]
        self.flex = [x for x in self.items if x.kind == "flex"]
        # rows under the header: just the flex tasks, or (detail) everything
        self.rows = (self.fixed + self.flex) if detail else self.flex
        height = self.HEAD + len(self.rows) * self.ROW + (8 if self.rows else 0) + 14
        super().__init__(t, height=height)
        self.day, self.on_toggle, self.on_open, self.last = day, on_toggle, on_open, last
        self.on_add = on_add
        self.hits = []  # (x0, y0, x1, y1, task, is_check); task None = add to this day

    def paint(self, p, w, h):
        t = self.t
        self.hits = []
        today = self.day == date.today()
        label = f"星期{WEEKDAY_CN[self.day.weekday()]}"
        f = font(17, bold=True)
        p.text(label, 6, self.HEAD / 2, t["accent"] if today else t["heading"], f)
        x = 6 + p.width(label, f) + 8
        right_edge = w - 4
        if self.on_add is not None:
            cx, cy, r = w - 6 - self.PLUS, self.HEAD / 2, self.PLUS
            p.circle(cx, cy, r, t["accent"])
            p.line(cx - r * 0.45, cy, cx + r * 0.45, cy, t["accent_text"], 2)
            p.line(cx, cy - r * 0.45, cx, cy + r * 0.45, t["accent_text"], 2)
            self.hits.append((cx - r - 10, 0, w, self.HEAD, None, False))
            self.hits.append((0, 0, x + 44, self.HEAD, None, False))  # 星期幾 + 日期
            right_edge = cx - r - 8
        p.text(f"{self.day.month}/{self.day.day}", x, self.HEAD / 2 + 2, t["sub"], font(10))
        x += 44
        cf = font(11)
        for task in ([] if self.detail else self.fixed):
            text = f"{task.time} {task.title}" if task.time else task.title
            if task.is_done(self.day):
                text = f"✓ {text}"
            cw = p.width(text, cf) + 24
            if x + cw > right_edge:
                p.text(f"+{len(self.fixed) - self.fixed.index(task)}", x, self.HEAD / 2,
                       t["sub"], cf)
                break
            fill = t["check"] if task.is_done(self.day) else chip_color(t, task)
            p.rect(x, self.HEAD / 2 - 14, cw, 28, fill, 14)
            p.text(text, x + 12, self.HEAD / 2, t["title"] if not t.get("dark") else "#2E3250",
                   cf)
            self.hits.append((x, 0, x + cw, self.HEAD, task, False))
            x += cw + 8

        y = self.HEAD
        for task in self.rows:
            done = task.is_done(self.day)
            bx, bw, bh = 6, w - 12, self.ROW - 8
            fill = "#FFFFFF" if not t.get("dark") else t["card"]
            edge = "#CFCFCF" if not t.get("dark") else t["card"]
            strip = chip_color(t, task) if task.kind == "fixed" else themes.dot(t, task)
            if done:  # finished rows turn a shade darker
                fill, edge, strip = darken(fill), darken(edge), darken(strip, 0.25)
            p.rect(bx, y, bw, bh, fill)
            p.outline(bx, y, bw, bh, edge, 0)
            p.rect(bx, y, 10, bh, strip)
            ink = t["title"] if t.get("dark") else "#111111"
            color = t["sub"] if done else ink
            if task.kind == "fixed":  # an event: when it is, not how long it takes
                right = f"{task.time} · 行程" if task.time else "整天 · 行程"
            else:
                right = f"{task.time} · {task.minutes}分" if task.time else f"{task.minutes}分"
            rf = font(9)
            rw = p.width(right, rf)
            tf = font(12)
            # a long title takes two lines (the row has room for that) instead of "…"
            lines = p.wrap(task.title, bw - rw - 70, tf, 2)
            ty = y + bh / 2 - (len(lines) - 1) * 8
            for line in lines:
                p.text(line, bx + 26, ty, color, tf)
                if done:  # dark strike-through bar over the dimmed title
                    p.line(bx + 26, ty + 1, bx + 26 + p.width(line, tf), ty + 1, ink, 1.5)
                ty += 16
            p.text(right, bx + bw - 34 - rw, y + bh / 2, t["sub"], rf)
            if done:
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
                if task is None:
                    self.on_add(self.day)
                elif is_check:
                    self.on_toggle(task, self.day)
                else:
                    self.on_open(task)
                return
