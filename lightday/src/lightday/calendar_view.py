"""月曆與週課表，畫在 toga.Canvas 上（每個平台都一樣）。"""

import calendar
import zlib
from datetime import date, datetime, timedelta

import toga
from toga.constants import Baseline
from toga.fonts import BOLD, SYSTEM
from toga.style.pack import Pack

from .holidays import holiday_on
from .scheduler import WEEKDAY_CN, items_on, to_min

PALETTE = [
    "#f2808b", "#d98ae8", "#ef86b9", "#3fc9dc", "#9c86ee",
    "#5bb4ef", "#3fcfb2", "#4ccf88", "#f59f4c", "#7a9ef5",
]
BG = "#ffffff"
GRID = "#ececec"
TEXT = "#222222"
MUTED = "#b4b4b4"
RED = "#e5484d"
ACCENT = "#1e9be9"
SELECTED = "#f0f0f0"
DONE = "#c9c9c9"

SMALL = toga.Font(SYSTEM, 8)
SMALL_BOLD = toga.Font(SYSTEM, 8, weight=BOLD)
NORMAL = toga.Font(SYSTEM, 10)
NORMAL_BOLD = toga.Font(SYSTEM, 10, weight=BOLD)


def color_for(title):
    """Same title -> same color, so a course keeps its color every week."""
    return PALETTE[zlib.crc32(title.encode("utf-8")) % len(PALETTE)]


class Painter:
    """Small helpers over the Canvas drawing API."""

    def __init__(self, canvas):
        self.c = canvas

    def clear(self):
        self.c.root_state.drawing_actions.clear()

    def rect(self, x, y, w, h, color, radius=0):
        with self.c.fill(color=color):
            if radius:
                self.c.round_rect(x, y, w, h, radius)
            else:
                self.c.rect(x, y, w, h)

    def outline(self, x, y, w, h, color, radius=0):
        with self.c.stroke(color=color, line_width=1.5):
            self.c.round_rect(x, y, w, h, radius)

    def circle(self, cx, cy, r, color):
        with self.c.fill(color=color):
            self.c.arc(cx, cy, r)

    def line(self, x1, y1, x2, y2, color, width=1):
        with self.c.stroke(color=color, line_width=width):
            self.c.move_to(x1, y1)
            self.c.line_to(x2, y2)

    def width(self, text, font):
        return self.c.measure_text(text, font)[0]

    def text(self, s, x, y, color, font, center=False, baseline=Baseline.TOP):
        if center:
            x -= self.width(s, font) / 2
        with self.c.state(fill_style=color):
            self.c.fill_text(s, x, y, font=font, baseline=baseline)

    def fit(self, s, width, font):
        """Cut `s` with an ellipsis so it fits in `width`."""
        if self.width(s, font) <= width:
            return s
        while s and self.width(s + "…", font) > width:
            s = s[:-1]
        return s + "…" if s else ""

    def wrap(self, s, width, font, max_lines):
        """Break `s` into lines character by character (works for 中文)."""
        lines, current = [], ""
        for ch in s:
            if current and self.width(current + ch, font) > width:
                lines.append(current)
                current = ch
            else:
                current += ch
        if current:
            lines.append(current)
        if len(lines) > max_lines > 0:
            lines = lines[:max_lines]
            lines[-1] = self.fit(lines[-1] + "…", width, font)
        return lines[:max(max_lines, 0)]


class MonthView:
    """像手機行事曆的月曆：每格顯示日期與彩色行程標籤，點日期選取。"""

    HEAD = 26
    CHIP = 17

    def __init__(self, get_tasks, on_select):
        self.get_tasks = get_tasks
        self.on_select = on_select
        self.selected = date.today()
        self.month = self.selected.replace(day=1)
        self.size = (0, 0)
        self.weeks = []
        self.canvas = toga.Canvas(
            style=Pack(flex=1), on_resize=self._resize, on_press=self._press
        )
        self.p = Painter(self.canvas)

    @property
    def title(self):
        return f"{self.month.year}年{self.month.month}月"

    def shift(self, months):
        index = self.month.year * 12 + self.month.month - 1 + months
        self.month = date(index // 12, index % 12 + 1, 1)
        self.draw()

    def go_today(self):
        self.selected = date.today()
        self.month = self.selected.replace(day=1)
        self.draw()

    def _resize(self, widget, width, height, **kwargs):
        self.size = (width, height)
        self.draw()

    def _press(self, widget, x, y, **kwargs):
        if not self.weeks or y < self.HEAD:
            return
        w, h = self.size
        row = int((y - self.HEAD) // ((h - self.HEAD) / len(self.weeks)))
        col = int(x // (w / 7))
        if 0 <= row < len(self.weeks) and 0 <= col < 7:
            self.selected = self.weeks[row][col]
            if self.selected.month != self.month.month:
                self.month = self.selected.replace(day=1)
            self.draw()
            self.on_select(self.selected)

    def draw(self):
        p, (w, h) = self.p, self.size
        p.clear()
        if w <= 0 or h <= 0:
            self.canvas.redraw()
            return
        today = date.today()
        tasks = self.get_tasks()
        self.weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(
            self.month.year, self.month.month
        )
        cw = w / 7
        rh = (h - self.HEAD) / len(self.weeks)
        p.rect(0, 0, w, h, BG)

        for i, name in enumerate("日一二三四五六"):
            p.text(f"週{name}", (i + 0.5) * cw, 6, RED if i == 0 else "#888888", SMALL, center=True)

        for r, week in enumerate(self.weeks):
            y = self.HEAD + r * rh
            p.line(0, y, w, y, GRID)
            for col, d in enumerate(week):
                x = col * cw
                in_month = d.month == self.month.month
                holiday = holiday_on(d)
                if d == self.selected:
                    p.rect(x, y + 1, cw, rh - 1, SELECTED)

                num_color = RED if (col == 0 or holiday) else TEXT
                if not in_month:
                    num_color = "#f4b4b6" if num_color == RED else MUTED
                cy = y + 14
                if d == today:
                    p.circle(x + cw / 2, cy, 11, "#111111")
                    num_color = "#ffffff"
                p.text(str(d.day), x + cw / 2, cy, num_color,
                       NORMAL_BOLD if d == today else NORMAL,
                       center=True, baseline=Baseline.MIDDLE)

                chips = [(holiday, RED)] if holiday else []
                for t in items_on(tasks, d):
                    label = ("✓" if t.done else "") + t.title
                    chips.append((label, DONE if t.done else color_for(t.title)))
                room = int((rh - 30) // (self.CHIP + 2))
                if len(chips) > room > 0:
                    chips = chips[:room - 1] + [(f"+{len(chips) - room + 1}", MUTED)]
                cy = y + 28
                for label, color in chips[:max(room, 0)]:
                    p.rect(x + 2, cy, cw - 4, self.CHIP, color, 4)
                    p.text(p.fit(label, cw - 8, SMALL_BOLD), x + cw / 2, cy + self.CHIP / 2,
                           "#ffffff", SMALL_BOLD, center=True, baseline=Baseline.MIDDLE)
                    cy += self.CHIP + 2
        self.canvas.redraw()


class WeekView:
    """像課表 App 的週課表：時間軸 + 彩色方塊。點方塊看詳情，點空白新增。"""

    HEAD = 48
    GUTTER = 30
    ROW = 56
    START = 7
    END = 23

    def __init__(self, get_tasks, on_task, on_empty):
        self.get_tasks = get_tasks
        self.on_task = on_task
        self.on_empty = on_empty
        self.go_today(draw=False)
        self.size = (0, 0)
        self.days = []
        self.blocks = []
        self.canvas = toga.Canvas(
            style=Pack(height=self.HEAD + (self.END - self.START) * self.ROW),
            on_resize=self._resize,
            on_press=self._press,
        )
        self.p = Painter(self.canvas)

    @property
    def title(self):
        end = self.week_start + timedelta(days=6)
        return f"{self.week_start.month}/{self.week_start.day} – {end.month}/{end.day}"

    def shift(self, weeks):
        self.week_start += timedelta(weeks=weeks)
        self.draw()

    def go_today(self, draw=True):
        today = date.today()
        self.week_start = today - timedelta(days=today.weekday())
        if draw:
            self.draw()

    def _resize(self, widget, width, height, **kwargs):
        self.size = (width, height)
        self.draw()

    def _press(self, widget, x, y, **kwargs):
        for bx, by, bw, bh, task in reversed(self.blocks):
            if bx <= x <= bx + bw and by <= y <= by + bh:
                self.on_task(task)
                return
        if y > self.HEAD and x > self.GUTTER and self.days:
            col = int((x - self.GUTTER) // ((self.size[0] - self.GUTTER) / len(self.days)))
            minutes = self.START * 60 + int((y - self.HEAD) / self.ROW * 2) * 30
            if 0 <= col < len(self.days):
                self.on_empty(self.days[col], f"{minutes // 60:02d}:{minutes % 60:02d}")

    def draw(self):
        p, (w, h) = self.p, self.size
        p.clear()
        self.blocks = []
        if w <= 0 or h <= 0:
            self.canvas.redraw()
            return
        today = date.today()
        tasks = self.get_tasks()
        week = [self.week_start + timedelta(days=i) for i in range(7)]
        timed = {d: [t for t in items_on(tasks, d) if t.time] for d in week}
        # 跟截圖一樣預設只顯示週一到週五；週末有東西才多兩欄
        self.days = week if timed[week[5]] or timed[week[6]] else week[:5]
        cw = (w - self.GUTTER) / len(self.days)
        p.rect(0, 0, w, h, BG)

        for i, d in enumerate(self.days):
            cx = self.GUTTER + (i + 0.5) * cw
            color = TEXT
            if d == today:
                p.rect(cx - 22, 4, 44, 40, ACCENT, 20)
                color = "#ffffff"
            p.text(WEEKDAY_CN[d.weekday()], cx, 8, color, NORMAL_BOLD, center=True)
            p.text(f"{d.month}/{d.day}", cx, 27, "#ffffff" if d == today else "#888888",
                   SMALL, center=True)
        p.line(0, self.HEAD, w, self.HEAD, GRID)

        for hour in range(self.START, self.END):
            y = self.HEAD + (hour - self.START) * self.ROW
            p.line(self.GUTTER - 4, y, w, y, GRID)
            p.text(str(hour), 8, y + 4, "#888888", SMALL)

        for i, d in enumerate(self.days):
            x0 = self.GUTTER + i * cw
            # Put overlapping items side by side
            lanes, placed = [], []
            for t in timed[d]:
                start = to_min(t.time)
                lane = next((n for n, end in enumerate(lanes) if end <= start), len(lanes))
                if lane == len(lanes):
                    lanes.append(0)
                lanes[lane] = start + t.minutes
                placed.append((t, lane))
            lane_w = cw / max(len(lanes), 1)
            for t, lane in placed:
                self._block(t, x0 + lane * lane_w, lane_w)

        if today in self.days:
            now = datetime.now()
            minutes = now.hour * 60 + now.minute
            if self.START * 60 <= minutes <= self.END * 60:
                x0 = self.GUTTER + self.days.index(today) * cw
                y = self.HEAD + (minutes - self.START * 60) / 60 * self.ROW
                p.circle(x0 + 3, y, 3.5, RED)
                p.line(x0, y, x0 + cw, y, RED, 1.5)
        self.canvas.redraw()

    def _block(self, t, x, width):
        p = self.p
        start = max(to_min(t.time), self.START * 60)
        end = min(to_min(t.time) + t.minutes, self.END * 60)
        if end <= start:
            return
        y = self.HEAD + (start - self.START * 60) / 60 * self.ROW + 1
        bh = max((end - start) / 60 * self.ROW - 2, 18)
        bx, bw = x + 2, width - 4
        color = color_for(t.title)
        if t.kind == "fixed":
            p.rect(bx, y, bw, bh, color, 8)
            fg, sub = "#ffffff", "#f7f7f7"
        else:  # 自動排進來的任務：白底彩框，跟固定行程區分
            color = DONE if t.done else color
            p.rect(bx, y, bw, bh, "#ffffff", 8)
            p.outline(bx, y, bw, bh, color, 8)
            fg = sub = color
        line_h = 13
        top = y + 4
        title = ("✓ " if t.done else "") + t.title
        if bh < line_h * 2 + 6:  # 太短的方塊：時間和標題擠一行
            p.text(p.fit(f"{t.time} {title}", bw - 8, SMALL_BOLD), bx + 4, y + 2, fg, SMALL_BOLD)
            self.blocks.append((bx, y, bw, bh, t))
            return
        p.text(p.fit(t.time, bw - 8, SMALL), bx + 4, top, sub, SMALL)
        max_lines = int((bh - 4 - line_h) // line_h)
        for n, line in enumerate(p.wrap(title, bw - 8, SMALL_BOLD, max_lines)):
            p.text(line, bx + 4, top + line_h * (n + 1), fg, SMALL_BOLD)
        self.blocks.append((bx, y, bw, bh, t))
