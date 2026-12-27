"""畫在 toga.Canvas 上的圓角元件（Toga 原生元件沒有圓角），每個平台長得一樣。"""

import asyncio
import math
import re

import toga
from toga.constants import Baseline
from toga.fonts import BOLD, SYSTEM
from toga.style.pack import Pack

from . import assets
from . import theme as themes

OUTLINE = "#1A1A1A"
NO_LINE_START = set("。，、；：！？」』）】》〉…,.;:!?)]")  # punctuation that ends a line, never starts one


_pending = {}  # toga.Canvas -> its WinForms impl, for canvases whose bitmap is out of date
_warming = {"scheduled": False, "paused": False}


def _cache_canvas_paint():
    """Windows: keep each canvas's last drawing as a bitmap and just copy that to the screen.

    Toga repaints a canvas by replaying every drawing command in Python (text goes through
    GraphicsPath, which is slow) each time any part of it is uncovered — e.g. on every
    frame while a page slides in, which made page switching lag. The drawing commands
    only change when the canvas is redrawn or resized, so between those the cached bitmap
    is identical and copying it is far cheaper.

    Pages that are off screen never get painted, so their bitmaps are also rendered ahead
    of time in idle moments (see warm_up); otherwise the first frames of a slide would
    have to draw the whole incoming page from scratch, and the slide would stutter as it
    starts.
    """
    try:
        # toga_winforms first: importing it loads pythonnet, which `System` needs
        from toga_winforms.widgets import canvas as winforms_canvas
        from System.Drawing import Bitmap, Graphics, GraphicsUnit
        from System.Drawing.Imaging import PixelFormat
    except ImportError:  # not running on Windows
        return

    cls = winforms_canvas.Canvas
    if getattr(cls, "_buff_cached", False):
        return
    redraw = cls.redraw

    def render(self):
        """Bring this canvas's bitmap up to date; returns it (None if it has no size)."""
        w, h = self.native.Width, self.native.Height
        if w <= 0 or h <= 0:
            return None
        bmp = getattr(self, "_cache_bmp", None)
        if bmp is None or getattr(self, "_cache_dirty", True) or self._cache_size != (w, h):
            new = Bitmap(w, h, PixelFormat.Format32bppPArgb)
            g = Graphics.FromImage(new)
            try:
                g.ScaleTransform(self.dpi_scale, self.dpi_scale)
                self.interface.root_state._draw(winforms_canvas.Context(self, g))
            except Exception:
                new.Dispose()  # keep the old picture rather than a half-drawn one
                raise
            finally:
                g.Dispose()
            # swap first, dispose after: a failure above must never leave a disposed
            # bitmap behind (every later paint of this canvas would throw and stay blank)
            self._cache_bmp, self._cache_size, self._cache_dirty = new, (w, h), False
            if bmp is not None:
                bmp.Dispose()
            bmp = new
        _pending.pop(self.interface, None)
        return bmp

    def cached_paint(self, panel, event, *args):
        bmp = render(self)
        if bmp is not None:
            # copy only the part that needs painting (a thin strip while a page slides in)
            clip = event.ClipRectangle
            event.Graphics.DrawImage(bmp, clip, clip, GraphicsUnit.Pixel)

    def dirty_redraw(self):
        self._cache_dirty = True
        _pending[self.interface] = self
        _schedule_warm()
        redraw(self)

    def resize(self, *args):
        _pending[self.interface] = self  # new size -> the bitmap has to be redone
        _schedule_warm()
        return winforms_resize(self, *args)

    winforms_resize = cls.winforms_resize
    # Event handlers are bound when a canvas is created, so this has to run before any
    # canvas exists (it does: on import of this module).
    cls.winforms_paint = cached_paint
    cls.winforms_resize = resize
    cls.redraw = dirty_redraw
    cls._buff_render = render
    cls._buff_cached = True


def _skip_unchanged_bounds():
    """Windows: don't move / resize a native control to where it already is.

    Toga lays out by calling set_bounds on every widget after every change; on WinForms
    that's two slow .NET property sets (Size, then Location) per widget even when
    nothing moved — about 20,000 calls (seconds) for one window resize. Now unchanged
    bounds are skipped, and a real change is one SetBounds call.
    """
    try:
        from toga_winforms.widgets import base as winforms_base
    except ImportError:  # not running on Windows
        return
    cls = winforms_base.Widget
    if getattr(cls, "_buff_bounds_patched", False):
        return

    def set_bounds(self, x, y, width, height):
        scaled = tuple(self.scale_in(v) for v in (x, y, width, height))
        if getattr(self, "_buff_bounds", None) == scaled:
            return
        self._buff_bounds = scaled
        self.native.SetBounds(*scaled)

    cls.set_bounds = set_bounds  # ScrollContainer etc. call this via super(): still fine
    cls._buff_bounds_patched = True


_skip_unchanged_bounds()


def reserve_scrollbar(scroll):
    """Windows: lay a vertical page ScrollContainer's content out once, at its final width.

    Toga lays the content out at the full width, notices it is taller than the view (so
    a scroll bar appears), lays it out again 17 px narrower -- and then switches
    AutoScroll off and on, which also throws the scroll position back to the top. On a
    page, every change (a settings row opening, a status line) therefore resized and
    repainted every row twice at two widths (flashing) and could jump the page. Here the
    scroll bar's width is always kept free, so there's one layout at the final width
    and the scroll position stays put. (A short page just keeps a 17 px empty margin.)
    """
    impl = scroll._impl
    try:
        from System.Windows.Forms import SystemInformation
        from toga_winforms.container import Container
    except ImportError:  # not Windows
        return

    def bar_width():
        """The vertical scroll bar's real width at this window's DPI (SystemInformation
        gives the 100 % value: 17 px, where 150 % needs 25 -- the content was then too
        wide and a horizontal scroll bar appeared)."""
        try:
            import ctypes

            dpi = round(96 * impl.dpi_scale)
            SM_CXVSCROLL = 2
            width = ctypes.windll.user32.GetSystemMetricsForDpi(SM_CXVSCROLL, dpi)
            if width > 0:
                return width + 1  # a pixel of slack for rounding
        except Exception:
            pass
        return round(SystemInformation.VerticalScrollBarWidth * getattr(impl, "dpi_scale", 1)) + 1

    def resize_content(width, height, *, force_refresh=False):
        bar = bar_width()
        Container.resize_content(impl, max(0, width - bar), height, force_refresh=force_refresh)

    def refreshed():
        impl.apply_layout(0, impl.interface.content.layout.height)  # width = the view

    impl.resize_content = resize_content
    impl.refreshed = refreshed


def _schedule_warm():
    if not _warming["scheduled"]:
        _warming["scheduled"] = True
        asyncio.get_event_loop().call_later(0.05, _warm_step)


def _warm_step():
    """Render one out-of-date bitmap, then come back on the next loop tick."""
    _warming["scheduled"] = False
    if _warming["paused"] or not _pending:
        if _pending:
            _schedule_warm()
        return
    canvas, impl = next(iter(_pending.items()))
    try:
        rendered = impl._buff_render() is not None
    except Exception:  # a canvas that was thrown away mid-way; nothing to draw
        rendered = False
    # A canvas with no size yet can't be drawn; its resize puts it back on the list.
    _pending.pop(canvas, None)
    if not rendered:
        impl._cache_dirty = True
    if _pending:
        _warming["scheduled"] = True
        asyncio.get_event_loop().call_soon(_warm_step)


def warm_up(container=None):
    """Bring every canvas bitmap inside `container` up to date now (all pending if None).

    Walks the whole widget tree rather than trusting the pending list, so a canvas that
    was resized or rebuilt in some way the list missed is still ready before a slide.
    """
    if container is None:
        targets = list(_pending.values())
    else:
        targets, stack = [], [container]
        while stack:
            node = stack.pop()
            impl = getattr(node, "_impl", None)
            if hasattr(impl, "_buff_render"):
                targets.append(impl)
            stack.extend(getattr(node, "children", None) or [])
            content = getattr(node, "content", None)  # ScrollContainer
            if isinstance(content, toga.Widget):
                stack.append(content)
    for impl in targets:
        try:
            impl._buff_render()
        except Exception:
            _pending.pop(impl.interface, None)


def pause_warming(paused):
    """Hold background rendering (e.g. while a page slides) so it can't steal frames."""
    _warming["paused"] = paused
    if not paused and _pending:
        _schedule_warm()


_cache_canvas_paint()


def font(size, bold=False):
    return toga.Font(SYSTEM, size, weight=BOLD) if bold else toga.Font(SYSTEM, size)


class Painter:
    """Small helpers over the Canvas drawing API."""

    def __init__(self, canvas):
        self.c = canvas

    def clear(self):
        self.c.root_state.drawing_actions.clear()

    def rect(self, x, y, w, h, color, radius=0):
        with self.c.fill(color=color):
            if radius:
                self.c.round_rect(x, y, w, h, min(radius, w / 2, h / 2))
            else:
                self.c.rect(x, y, w, h)

    def outline(self, x, y, w, h, color, radius=0, width=1.0):
        with self.c.stroke(color=color, line_width=width):
            self.c.round_rect(x, y, w, h, min(radius, w / 2, h / 2))

    def circle(self, cx, cy, r, color, stroke=None, width=2.0):
        with self.c.fill(color=color):
            self.c.arc(cx, cy, r)
        if stroke:
            with self.c.stroke(color=stroke, line_width=width):
                self.c.arc(cx, cy, r)

    def ellipse(self, cx, cy, rx, ry, color, stroke=None, width=2.0, rotation=0.0):
        with self.c.fill(color=color):
            self.c.ellipse(cx, cy, rx, ry, rotation)
        if stroke:
            with self.c.stroke(color=stroke, line_width=width):
                self.c.ellipse(cx, cy, rx, ry, rotation)

    def polygon(self, points, color, stroke=None, width=2.0):
        def path():
            self.c.move_to(*points[0])
            for pt in points[1:]:
                self.c.line_to(*pt)
            self.c.line_to(*points[0])

        with self.c.fill(color=color):
            path()
        if stroke:
            with self.c.stroke(color=stroke, line_width=width):
                path()

    def line(self, x1, y1, x2, y2, color, width=1.0):
        with self.c.stroke(color=color, line_width=width):
            self.c.move_to(x1, y1)
            self.c.line_to(x2, y2)

    def polyline(self, points, color, width=1.5):
        with self.c.stroke(color=color, line_width=width):
            self.c.move_to(*points[0])
            for pt in points[1:]:
                self.c.line_to(*pt)

    def arc(self, cx, cy, r, start, end, color, width=1.5):
        with self.c.stroke(color=color, line_width=width):
            self.c.arc(cx, cy, r, start, end)

    def curve(self, start, c1, c2, end, color, width=2.0):
        with self.c.stroke(color=color, line_width=width):
            self.c.move_to(*start)
            self.c.bezier_curve_to(*c1, *c2, *end)

    def width(self, text, fnt):
        if not text:  # toga's WinForms measure_text crashes on ""
            return 0
        return self.c.measure_text(text, fnt)[0]

    def text(self, s, x, y, color, fnt, center=False, right=False, baseline=Baseline.MIDDLE):
        if center:
            x -= self.width(s, fnt) / 2
        elif right:
            x -= self.width(s, fnt)
        with self.c.state(fill_style=color):
            self.c.fill_text(s, x, y, font=fnt, baseline=baseline)

    def fit(self, s, width, fnt):
        """Cut `s` with an ellipsis so it fits in `width`."""
        if self.width(s, fnt) <= width:
            return s
        while s and self.width(s + "…", fnt) > width:
            s = s[:-1]
        return s + "…" if s else ""

    def wrap(self, s, width, fnt, max_lines):
        """Break `s` into lines: between any two 中文 characters, but English words /
        numbers ("Claude", "API", "23:59") stay whole unless one alone is too wide.
        Keeps \\n."""
        lines = []
        for para in s.split("\n"):
            current = ""
            for token in re.findall(r"[A-Za-z0-9_'’.:/\-–]+|.", para):  # (– keeps 16:00–22:00 whole)
                # closing punctuation never starts a line (it may poke out a little instead)
                if (not current or token in NO_LINE_START
                        or self.width(current + token, fnt) <= width):
                    current += token
                    continue
                lines.append(current.rstrip())
                current = token.lstrip()
                # a single word wider than the line: break it by characters after all
                while len(current) > 1 and self.width(current, fnt) > width:
                    cut = len(current) - 1
                    while cut > 1 and self.width(current[:cut], fnt) > width:
                        cut -= 1
                    lines.append(current[:cut])
                    current = current[cut:]
            lines.append(current)
        if len(lines) > max_lines > 0:
            lines = lines[:max_lines]
            lines[-1] = self.fit(lines[-1] + "…", width, fnt)
        return lines

    def check(self, cx, cy, r, color):
        self.polyline(
            [(cx - r * 0.45, cy), (cx - r * 0.1, cy + r * 0.38), (cx + r * 0.5, cy - r * 0.35)],
            color, width=max(r * 0.22, 1.6),
        )


SWIPE_MIN = 70  # px a press has to travel sideways to count as a swipe


class Drawn:
    """A Canvas that repaints itself whenever it is resized.

    A tap calls press(x, y) when the finger / mouse is released. Dragging sideways
    instead moves the pages: with Drawn.page_dragger set (the app does, on desktop), the
    pages follow the pointer like a phone's home screen and settle on a page when it is
    let go; without it a sideways swipe goes to Drawn.on_swipe(step): +1 = next page
    (swipe left), -1 = previous page.
    """

    on_swipe = None
    page_dragger = None  # object with down() / drag() -> bool / release(), set by the app

    def __init__(self, t, height=None, width=None, on_press=None, **style):
        self.t = t
        self.on_press = on_press
        if height:
            style["height"] = height
        if width:
            style["width"] = width
        self.canvas = toga.Canvas(
            style=Pack(**style), on_resize=self._resize, on_press=self._press,
            on_drag=self._drag, on_release=self._release,
        )
        self.canvas._drawn = self  # (for repaint_stale)
        self.p = Painter(self.canvas)
        self.size = (0, 0)
        self._down = None

    def _resize(self, widget, width, height, **kwargs):
        """Repaint at the new size: once, after the layout has settled.

        One window resize makes Toga lay everything out several times, firing this many
        times per canvas, mostly with the size it already has. Repainting each time
        made resizing take seconds per step. Now same-size calls are ignored; the first
        real change is drawn at once (so the canvas never shows its old drawing at the new
        size -- that flashed when a settings row opened), and any further changes in the
        same burst are drawn once more at the end of it.
        """
        if (width, height) == self.size:
            return
        self.size = (width, height)
        if getattr(self, "_in_burst", False):
            self._redraw_after_burst = True  # drawn once when this burst is over
            return
        self.redraw()
        self._in_burst, self._redraw_after_burst = True, False
        try:
            asyncio.get_event_loop().call_soon(self._end_burst)
        except RuntimeError:  # no event loop (e.g. tests)
            self._in_burst = False

    def _end_burst(self):
        self._in_burst = False
        if self._redraw_after_burst:
            self._redraw_after_burst = False
            self.redraw()

    def _press(self, widget, x, y, **kwargs):
        self._down = (x, y)
        self._paging = False
        if Drawn.page_dragger:
            Drawn.page_dragger.down()

    def _drag(self, widget, x, y, **kwargs):
        if self._down is None or not Drawn.page_dragger:
            return
        # the dragger decides (in screen coordinates: this canvas moves with the pages)
        # whether this has become a sideways page drag, and then moves the pages
        if Drawn.page_dragger.drag(vertical=abs(y - self._down[1])):
            self._paging = True

    def _release(self, widget, x, y, **kwargs):
        if self._down is None:
            return
        (x0, y0), self._down = self._down, None
        if getattr(self, "_paging", False):
            self._paging = False
            Drawn.page_dragger.release()  # settle on a page; not a tap
            return
        if Drawn.page_dragger:
            Drawn.page_dragger.cancel()
        dx, dy = x - x0, y - y0
        if abs(dx) >= SWIPE_MIN and abs(dx) > 1.5 * abs(dy):
            if Drawn.on_swipe:
                Drawn.on_swipe(1 if dx < 0 else -1)
        elif abs(dx) < SWIPE_MIN and abs(dy) < SWIPE_MIN:
            self.press(x0, y0)

    def press(self, x, y):
        if self.on_press:
            self.on_press(self)

    def redraw(self):
        """Paint again at the current size.

        paint() may change the canvas's height (a card growing for a long title). Where
        that resizes the canvas at once (macOS), redraw() comes back in the middle of
        that paint: mixing the two drew the text twice. So it only leaves a note, and
        the paint is redone from the start when the first one is through.
        """
        if getattr(self, "_painting", False):
            self._paint_again = True
            return
        self._painting = True
        try:
            for _ in range(3):  # (settles after one repeat; never loops for good)
                self._paint_again = False
                w, h = self.size
                self.p.clear()
                if w > 0 and h > 0:
                    self.p.rect(0, 0, w, h, self.t["bg"])
                    self.paint(self.p, w, h)
                if not self._paint_again:
                    break
        finally:
            self._painting = False
        self.canvas.redraw()

    def paint(self, p, w, h):
        raise NotImplementedError


def repaint_stale(widget, force=False):
    """Repaint the Drawn canvases under `widget` that were drawn while it was hidden.

    Windows: while a box isn't in the window (the settings / tutorial / gift screens are
    shown instead), Toga's canvases in it have no window and a DPI scale of 1. Pages
    built and drawn then (rebuilt behind the settings for a new pet or theme) kept that
    drawing once they were shown again -- half size, squeezed into the top-left corner --
    as no resize event comes to redraw them. force: repaint all of them (the pages were
    rebuilt while hidden); else only those whose size changed meanwhile.
    """
    stack = [widget]
    while stack:
        w = stack.pop()
        drawn = getattr(w, "_drawn", None)
        if drawn is not None:
            size = (w.layout.content_width, w.layout.content_height)
            if size[0] > 0 and size[1] > 0 and (force or size != drawn.size):
                drawn.size = size
                drawn.redraw()
        stack.extend(getattr(w, "children", None) or [])
        if isinstance(w, toga.ScrollContainer) and w.content is not None:
            stack.append(w.content)


class SplashScreen(Drawn):
    """The loading screen shown while the app starts: resources/splash.png (the
    Loading畫面 artwork, half size) on white, scaled to fit any window."""

    WHITE = "#FFFFFF"

    def __init__(self):
        super().__init__({"bg": self.WHITE}, flex=1, background_color=self.WHITE)

    def paint(self, p, w, h):
        p.rect(0, 0, w, h, self.WHITE)
        img = assets.image("splash.png")
        if img is not None:
            draw_fitted(p, img, 0, 0, w, h)


class AIProgress(Drawn):
    """AI 排程進度卡：步驟（準備→連線→思考→寫出排程→完成）+ 進度條 + 目前在做什麼。

    Hidden (height 0) until start(); the app calls step() as the request goes and
    tick() a few times a second so the bar keeps moving while Claude is thinking.
    """

    STEPS = ["準備", "連線", "思考", "寫出排程", "完成"]
    HEIGHT = 112

    def __init__(self, t):
        super().__init__(t, height=1)
        self.canvas.style.height = 0  # hidden until start() (height=0 above would mean "unset")
        self.active = False
        self.stage, self.detail, self.started, self.found = 0, "", 0.0, 0
        self.fraction = 0.0

    def start(self, now):
        self.active, self.stage, self.detail = True, 0, "整理你的內容…"
        self.started, self.found, self.fraction = now, 0, 0.0
        self.canvas.style.height = self.HEIGHT
        self.redraw()

    def stop(self):
        self.active = False
        self.canvas.style.height = 0

    def step(self, stage, detail):
        self.stage, self.detail = max(self.stage, stage), detail
        self.redraw()

    def tick(self, now):
        """Move the bar: each step owns a slice of it; inside a step it creeps towards
        the end of the slice (never reaching it) since we can't know how long it takes."""
        if not self.active:
            return
        spent = now - self.started
        lo = self.stage / (len(self.STEPS) - 1)
        hi = (self.stage + 1) / (len(self.STEPS) - 1)
        creep = 1 - math.exp(-spent / 25)  # slowly towards the slice end
        self.fraction = max(self.fraction, min(1.0, lo + (hi - lo) * 0.9 * creep))
        self.seconds = int(spent)
        self.redraw()

    def paint(self, p, w, h):
        if not self.active or h < 10:
            return
        t = self.t
        p.rect(0, 0, w, h, t["card"], 14)
        n = len(self.STEPS)
        # the steps, with dots: done = filled, current = ring, later = grey
        gap = (w - 40) / (n - 1)
        for i, name in enumerate(self.STEPS):
            cx, cy = 20 + i * gap, 22
            if i < self.stage:
                p.circle(cx, cy, 7, t["accent"])
            elif i == self.stage:
                p.circle(cx, cy, 7, t["card"], stroke=t["accent"], width=2.5)
            else:
                p.circle(cx, cy, 5, t["line"])
            color = t["title"] if i <= self.stage else t["sub"]
            p.text(name, cx, cy + 20, color, font(10, bold=i == self.stage), center=True)
        # the bar
        bx, by, bw, bh = 16, 62, w - 32, 8
        p.rect(bx, by, bw, bh, t["line"], 4)
        p.rect(bx, by, max(bh, bw * self.fraction), bh, t["accent"], 4)
        secs = getattr(self, "seconds", 0)
        line = f"{self.detail}（{secs} 秒）" if self.stage < n - 1 else self.detail
        p.text(p.fit(line, w - 32, font(11)), w / 2, 90, t["title"], font(11), center=True)


class Pill(Drawn):
    """圓角膠囊：日期列、頁面標題、按鈕。"""

    def __init__(self, t, text, height=52, size=17, bold=True, bg=None, fg=None,
                 border=None, align="center", width=None, on_press=None, min_size=None):
        """min_size: a text too long for the pill gets smaller, down to this."""
        super().__init__(t, height=height, width=width, on_press=on_press)
        self.text, self.font, self.align = text, font(size, bold), align
        self.sizes = [font(s, bold) for s in range(size, (min_size or size) - 1, -1)]
        self.bg, self.fg = bg or t["pill"], fg or t["pill_text"]
        self.border = border if border is not None else t["pill_border"]

    def set_text(self, text):
        self.text = text
        self.redraw()

    def paint(self, p, w, h):
        p.rect(1, 1, w - 2, h - 2, self.bg, h / 2)
        if self.border:
            p.outline(1, 1, w - 2, h - 2, self.border, h / 2)
        if self.align == "center":
            fnt = next((f for f in self.sizes if p.width(self.text, f) <= w - 24),
                       self.sizes[-1])
            room = w - (24 if len(self.sizes) == 1 else 10)  # (the smallest may go nearer the ends)
            p.text(p.fit(self.text, room, fnt), w / 2, h / 2, self.fg, fnt, center=True)
        else:
            p.text(p.fit(self.text, w - 24, self.font), 22, h / 2, self.fg, self.font)


class StreakBadge(Drawn):
    """主頁日期左側的連續打卡火焰。Gray until today counts; animate_checkin() plays the
    flame and then shows the new number."""

    def __init__(self, t, count=0, active=False):
        super().__init__(t, height=50, width=73)
        self.count = count
        self.active = active
        self.animation_progress = None
        self.animation_task = None

    def set_status(self, count, active):
        """Without animation (one that is playing ends here)."""
        task, self.animation_task = self.animation_task, None
        if task is not None:
            task.cancel()
        self.animation_progress = None
        self.count = count
        self.active = active
        self.redraw()

    def animate_checkin(self, count):
        self.set_status(self.count, self.active)
        self.animation_task = asyncio.ensure_future(self._animate_checkin(count))

    async def _animate_checkin(self, count):
        for i in range(9):
            self.animation_progress = i / 8
            self.redraw()
            await asyncio.sleep(0.2)
        self.animation_task = None
        self.set_status(count, True)

    def paint(self, p, w, h):
        bg = "#EAEAEA" if not self.t.get("dark") else self.t["card"]
        p.rect(1, 1, w - 2, h - 2, bg, h / 2)

        if self.active or self.animation_progress is not None:
            if self.animation_progress is None:
                frame = 2
            else:
                frame = round(self.animation_progress * 8) % 3
            img = assets.image(f"home/streak/checkin/{frame}.png")
        else:
            img = assets.image("home/streak/checkin/idle.png")
        if img is not None:
            draw_fitted(p, img, 7, 9, 25, 33)

        number_color = "#777777" if not self.active else self.t["pill_text"]
        p.text(f"{self.count:02d}", w - 8, h / 2 + 2, number_color,
               font(15 if self.count < 100 else 12, True), right=True)


class ArrowHeader(Pill):
    """◀  November 2026  ▶"""

    def __init__(self, t, text, on_prev, on_next):
        dark = t.get("dark")
        super().__init__(t, text, height=52, size=17, bg=t["card"] if dark else "#EBEBEB",
                         fg=t["title"] if dark else "#8A8178")
        self.on_prev, self.on_next = on_prev, on_next

    def paint(self, p, w, h):
        p.rect(1, 1, w - 2, h - 2, self.bg, 12)
        p.text(self.text, w / 2, h / 2, self.fg, self.font, center=True)
        arrow = "#C5CDD8"
        p.polygon([(22, h / 2), (40, h / 2 - 10), (40, h / 2 + 10)], arrow)
        p.polygon([(w - 22, h / 2), (w - 40, h / 2 - 10), (w - 40, h / 2 + 10)], arrow)

    def press(self, x, y):
        if x < self.size[0] / 3:
            self.on_prev()
        elif x > self.size[0] * 2 / 3:
            self.on_next()


class Heading(Drawn):
    """——— 今日任務 ———"""

    def __init__(self, t, text):
        super().__init__(t, height=44)
        self.text = text

    def paint(self, p, w, h):
        f = font(18, bold=True)
        tw = p.width(self.text, f)
        p.text(self.text, w / 2, h / 2, self.t["heading"], f, center=True)
        p.line(0, h / 2, w / 2 - tw / 2 - 28, h / 2, self.t["line"])
        p.line(w / 2 + tw / 2 + 28, h / 2, w, h / 2, self.t["line"])


class TaskCard(Drawn):
    """今日任務 / AI 整理結果的卡片：圓點 + 標題 + 副標 + 右邊打勾圈或編輯鈕。

    Long titles / notes wrap (up to MAX_LINES each) and the card grows to fit.
    """

    MIN_H, MAX_LINES, TITLE_LH, SUB_LH = 78, 3, 19, 15

    def __init__(self, t, task, sub, on_check=None, on_open=None, mode="check", day=None):
        """day: the date it is shown for (a weekly event has a check mark for each)."""
        super().__init__(t, height=self.MIN_H)
        self.day = day
        self.task, self.sub, self.mode = task, sub, mode
        self.on_check, self.on_open = on_check, on_open

    def paint(self, p, w, h):
        t, task = self.t, self.task
        p.rect(1, 4, w - 2, h - 8, t["card"], 28)
        if t["card_border"]:
            p.outline(1, 4, w - 2, h - 8, t["card_border"], 28)
        p.circle(34, h / 2, 8, themes.dot(t, task))

        # Title and note wrap onto more lines instead of being cut off with "…"
        room = w - 58 - 64
        title_font, sub_font = font(14), font(10)
        titles = p.wrap(task.title, room, title_font, self.MAX_LINES)
        subs = p.wrap(self.sub, room, sub_font, self.MAX_LINES) if self.sub else []
        block = len(titles) * self.TITLE_LH + (len(subs) * self.SUB_LH + 4 if subs else 0)
        needed = max(self.MIN_H, block + 34)
        if needed > h + 1:
            # Grow only (never shrink back): a height that follows the width could
            # otherwise bounce with the page's scroll bar. Repaints at the new height.
            self.canvas.style.height = needed
        y = h / 2 - block / 2 + self.TITLE_LH / 2
        done = task.is_done(self.day)
        color = t["sub"] if done else t["title"]
        for line in titles:
            p.text(line, 58, y, color, title_font)
            if done:
                p.line(58, y + 1, 58 + p.width(line, title_font), y + 1, color, 1.2)
            y += self.TITLE_LH
        y += 4 - self.TITLE_LH / 2 + self.SUB_LH / 2
        for line in subs:
            p.text(line, 58, y, t["sub"], sub_font)
            y += self.SUB_LH

        cx, cy = w - 40, h / 2
        if self.mode == "check":
            if done:
                p.circle(cx, cy, 11, t["accent"])
                p.check(cx, cy, 11, t["accent_text"])
            else:
                p.circle(cx, cy, 10, t["check"])
        elif (icon := assets.image("icons/edit.png")) is not None:
            draw_fitted(p, icon, cx - 15, cy - 15, 30, 30)
        else:  # 編輯鈕 glyph until icons/edit.png is added
            ink = t["sub"]
            p.polyline([(cx + 2, cy - 11), (cx - 12, cy - 11), (cx - 12, cy + 11),
                        (cx + 10, cy + 11), (cx + 10, cy - 1)], ink, 1.4)
            p.polyline([(cx - 4, cy + 4), (cx - 3, cy - 1), (cx + 8, cy - 12),
                        (cx + 12, cy - 8), (cx + 1, cy + 3), (cx - 4, cy + 4)], ink, 1.4)

    def press(self, x, y):
        cx, cy = self.size[0] - 40, self.size[1] / 2
        if self.on_check and abs(x - cx) <= 16 and abs(y - cy) <= 16:
            self.on_check(self.task)
        elif self.on_open:
            self.on_open(self.task)


class Segmented(Drawn):
    """兩個選項的切換鈕：週計劃 / 月計劃、好情緒罐罐 / 壞情緒廢紙簍。"""

    def __init__(self, t, options, index, on_change, colors=None):
        super().__init__(t, height=48)
        self.options, self.index, self.on_change = options, index, on_change
        self.colors = colors or (t["seg_bg"], t["seg_on"], t["seg_text"], t["seg_on_text"])

    def paint(self, p, w, h):
        bg, on, text, on_text = self.colors
        p.rect(0, 0, w, h, bg, 12)
        half = w / len(self.options)
        p.rect(self.index * half + 2, 2, half - 4, h - 4, on, 10)
        f = font(15)
        for i, label in enumerate(self.options):
            p.text(label, (i + 0.5) * half, h / 2, on_text if i == self.index else text, f,
                   center=True)

    def press(self, x, y):
        index = min(int(x // (self.size[0] / len(self.options))), len(self.options) - 1)
        if index != self.index:
            self.index = index
            self.redraw()
            self.on_change(index)


class RoundButton(Drawn):
    """圓形按鈕：語音輸入的麥克風、新增的加號。"""

    def __init__(self, t, icon, diameter, color, on_press):
        super().__init__(t, height=diameter, width=diameter, on_press=on_press)
        self.icon, self.color = icon, color

    def paint(self, p, w, h):
        r = min(w, h) / 2 - 1
        cx, cy = w / 2, h / 2
        p.circle(cx, cy, r, self.color)
        ink = self.t["accent_text"]
        if self.icon == "plus":
            s = r * 0.38
            p.line(cx - s, cy, cx + s, cy, ink, 1.5)
            p.line(cx, cy - s, cx, cy + s, ink, 1.5)
        elif (icon := assets.image("icons/mic.png")) is not None:
            draw_fitted(p, icon, cx - r * 0.45, cy - r * 0.45, r * 0.9, r * 0.9)
        else:  # mic (simple glyph until icons/mic.png is added)
            s = r / 48
            p.outline(cx - 9 * s, cy - 26 * s, 18 * s, 32 * s, ink, 9 * s, 1.6)
            p.arc(cx, cy - 4 * s, 17 * s, 0, math.pi, ink, 1.6)
            p.line(cx, cy + 13 * s, cx, cy + 24 * s, ink, 1.6)
            p.line(cx - 13 * s, cy + 24 * s, cx + 13 * s, cy + 24 * s, ink, 1.6)


class IconCircle(Drawn):
    """A light grey circle with an icon picture in it (the ⚙ next to 主頁's date)."""

    def __init__(self, t, icon, diameter, on_press):
        super().__init__(t, height=diameter, width=diameter, on_press=on_press)
        self.icon = icon

    def paint(self, p, w, h):
        r = min(w, h) / 2 - 1
        p.circle(w / 2, h / 2, r, "#EAEAEA" if not self.t.get("dark") else self.t["card"])
        img = assets.image(self.icon)
        if img is not None:
            draw_fitted(p, img, w / 2 - r * 0.7, h / 2 - r * 0.7, r * 1.4, r * 1.4)


def draw_fitted(p, img, x, y, w, h):
    """Draw `img` inside the box (x, y, w, h), keeping its aspect ratio, centered."""
    iw, ih = img.size
    scale = min(w / iw, h / ih)
    dw, dh = iw * scale, ih * scale
    p.c.draw_image(img, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh)


def draw_missing(p, x, y, w, h, name, color):
    """Placeholder when an original picture hasn't been added to resources/ yet."""
    with p.c.stroke(color=color, line_width=1, line_dash=[4, 3]):
        p.c.round_rect(x, y, w, h, 8)
    f = font(8)
    for i, line in enumerate(p.wrap("缺少圖片\n" + name, w - 6, f, 4)):
        p.text(line, x + w / 2, y + 12 + i * 12, color, f, center=True)


# ---------------------------------------------------------------- 底部導覽列

class NavBar(Drawn):
    """底部的 主頁 / 行程 / 新增 / 情緒 / 好友（圖示用設計稿的原圖）。"""

    LABELS = ["主頁", "行程", "新增", "情緒", "好友"]  # (設定: the ⚙ on 主頁)

    def __init__(self, t, current, on_select):
        super().__init__(t, height=86)
        self.current, self.on_select = current, on_select

    def select(self, index):
        self.current = index
        self.redraw()

    def paint(self, p, w, h):
        t = self.t
        p.rect(1, 4, w - 2, h - 8, t["nav"], (h - 8) / 2)
        if t["nav_border"]:
            p.outline(1, 4, w - 2, h - 8, t["nav_border"], (h - 8) / 2)
        slot = (w - 30) / 5
        size = min(46, slot - 8)
        top = 9
        for i, label in enumerate(self.LABELS):
            cx = 15 + slot * (i + 0.5)
            name = assets.NAV_ICONS[i]
            if name is None:  # 中間的「＋」
                r = size * 0.48
                p.circle(cx, top + size / 2, r, t["accent"])
                p.line(cx - r * 0.4, top + size / 2, cx + r * 0.4, top + size / 2,
                       t["accent_text"], 1.5)
                p.line(cx, top + size / 2 - r * 0.4, cx, top + size / 2 + r * 0.4,
                       t["accent_text"], 1.5)
            elif (img := assets.image(name)) is not None:
                draw_fitted(p, img, cx - size / 2, top, size, size)
            else:
                draw_missing(p, cx - size / 2, top, size, size, name.split("/")[-1], t["sub"])
            selected = i == self.current
            p.text(label, cx, h - 17, t["nav_text"], font(10, bold=selected), center=True)
            if selected:
                tw = p.width(label, font(10, bold=True))
                p.line(cx - tw / 2, h - 9, cx + tw / 2, h - 9, t["nav_text"], 1.5)

    def press(self, x, y):
        index = int((x - 15) // ((self.size[0] - 30) / 5))
        if 0 <= index < 5:
            self.on_select(index)


# ---------------------------------------------------------------- 寵物

class DesktopPet(Drawn):
    """像「桌面寵物」一樣待在左下角（導覽列正上方）的小貓。

    平常面向右、停在跑步動畫的第一格不動；換頁（左右滑或點導覽列）時原地跑一輪，
    往下一頁朝右跑、往上一頁朝左跑（左右翻轉），跑完就朝那個方向坐著。動畫格來自那隻寵物的
    hop/ 資料夾（見 assets.PETS）。
    """

    RUN_TIME = 0.96  # s for one hop (the GIF's own pace); the app can override it

    def __init__(self, t, size=120, pet_name=assets.DEFAULT_PET):
        super().__init__(t, height=size, width=size * 1.25)
        self.pet_name = pet_name
        self.facing = "right"
        self.frame = 0
        self.run_start = 0.0
        self.task = None

    def run(self, step):
        """Play the run animation; step > 0 = moving to the next page, < 0 = previous."""
        self.facing = assets.run_facing(step)  # original frames (see assets)
        count = len(assets.run_frames(self.facing, self.pet_name))
        if not count:
            return
        self.run_start = asyncio.get_event_loop().time()  # a new page change restarts the run
        if self.task is None:
            self.task = asyncio.ensure_future(self._run(count))
        else:
            self.redraw()

    async def _run(self, count):
        """Play the hop over exactly RUN_TIME s, timed by the clock
        rather than by per-frame sleeps, which drift with the OS timer."""
        loop = asyncio.get_running_loop()
        try:
            while (k := (loop.time() - self.run_start) / self.RUN_TIME) < 1:
                frame = (min(int(k * count), count - 1) + 1) % count  # 1, 2, ... then 0 = sit
                if frame != self.frame:
                    self.frame = frame
                    self.redraw()
                await asyncio.sleep(1 / 120)
        finally:
            self.task = None
            # sit in the original pose: the tail always on the same side, however it ran
            self.frame, self.facing = 0, assets.SIT_FACING
            self.redraw()

    def paint(self, p, w, h):
        frames = assets.run_frames(self.facing, self.pet_name)
        if not frames:
            return
        img = frames[self.frame % len(frames)]
        ih = h - 8
        iw = min(w, ih * img.size[0] / img.size[1])
        ih = iw * img.size[1] / img.size[0]
        p.ellipse(w / 2, h - 5, iw * 0.3, 3.5, self.t["line"])  # shadow
        p.c.draw_image(img, (w - iw) / 2, h - 6 - ih, iw, ih)


def _fit_image_rect(image_size, x, y, width, height):
    scale = min(width / image_size[0], height / image_size[1])
    image_width, image_height = image_size[0] * scale, image_size[1] * scale
    return (
        x + (width - image_width) / 2,
        y + (height - image_height) / 2,
        image_width,
        image_height,
    )


def _align_image_visible_bounds(visible_bounds, target_bounds):
    left, top, right, bottom = visible_bounds
    target_x, target_y, target_width, target_height = target_bounds
    image_width = target_width / (right - left)
    image_height = target_height / (bottom - top)
    return (
        target_x - left * image_width,
        target_y - top * image_height,
        image_width,
        image_height,
    )


class PetView(Drawn):
    """主頁：寵物說的一句話（寵物頭上的對話框）+ 寵物插畫。點寵物就是摸摸（on_pet），
    有 petted 動畫的寵物會播放它（設計稿 home.png、petted.GIF）。"""

    TEXT_H = 76  # the speech bubble above the pet (two lines and its tail)
    BUBBLE_FONT, LINE_H, PAD_X, PAD_Y, TAIL = 13, 20, 14, 9, 12

    def __init__(self, t, pet_name, message, on_pet=None):
        super().__init__(t, height=330)
        self.pet_name, self.message = pet_name, message
        self.on_pet = on_pet
        self.petting = None  # frame of the petted animation being shown, else None
        self.state = "normal"
        self.frame = 0
        self.animation_task = None
        self.hide_pet = False  # True while the floating desktop pet is standing in for it
        self.pet_visible = None  # (x, y, w, h) of the drawn cat itself, in canvas px
        self.pet_rect = None  # (x, y, w, h) of the whole picture, in canvas px

    def set_pet_hidden(self, hidden):
        if hidden != self.hide_pet:
            self.hide_pet = hidden
            self.redraw()

    def show(self, message, state=None):
        self.message = message
        state = state or self.state
        if state != self.state:
            self._cancel_animation()
            self.state = state
            self.frame = 0
            if state == "complete":
                info, frames = assets.clip_frames(self.pet_name, "done")
                if frames:  # all of today's tasks done: a big yawn first, then the stars
                    self.animation_task = asyncio.ensure_future(
                        self._animate_clip(info, frames, self._start_stars))
                else:
                    self._start_stars()
        self.redraw()

    def _start_stars(self):
        if self.state == "complete" and assets.pet_effect(self.pet_name, "star1"):
            self.animation_task = asyncio.ensure_future(self._animate_complete())
        self.redraw()

    def pet(self, message, return_message, return_state):
        """Petted: play the pet's petted animation (falls back to the heart animation)."""
        info, frames = assets.petted_frames(self.pet_name)
        if not frames:
            self.pat(message, return_message, return_state)
            return
        self._cancel_animation()
        self.message = message
        def after():
            self.show(return_message, return_state)
            if self.state == "complete" and self.animation_task is None:
                self._start_stars()  # (petting stopped them; the day is still done)

        self.animation_task = asyncio.ensure_future(self._animate_clip(info, frames, after))

    async def _animate_clip(self, info, frames, after):
        """Play a clip (petted, yawn) once, its pet lined up on the home picture; then
        after() (unless something else has taken over meanwhile)."""
        task = asyncio.current_task()
        self.clip = (info, frames)
        loop = asyncio.get_running_loop()
        step = float(info.get("frame_time", 0.11))
        try:
            start = loop.time()
            while (i := int((loop.time() - start) / step)) < len(frames):
                if i != self.petting:
                    self.petting = i
                    self.redraw()
                await asyncio.sleep(1 / 60)
        finally:
            self.petting = None
            if self.animation_task is task:
                self.animation_task = None
                after()

    def press(self, x, y):
        """A tap on the pet (not on the text) pets it."""
        if self.on_pet is None or self.pet_visible is None:
            return
        px, py, pw, ph = self.pet_visible
        margin = 14
        if px - margin <= x <= px + pw + margin and py - margin <= y <= py + ph + margin:
            self.on_pet()

    def pat(self, message, return_message, return_state):
        self._cancel_animation()
        self.message = message
        self.state = "happy"
        self.frame = 0
        self.animation_task = asyncio.ensure_future(
            self._animate_pat(return_message, return_state)
        )
        self.redraw()

    def _cancel_animation(self):
        task, self.animation_task = self.animation_task, None
        if task is not None:
            task.cancel()
        self.petting = None

    def stop_animation(self):
        self._cancel_animation()

    async def _animate_pat(self, return_message, return_state):
        task = asyncio.current_task()
        try:
            for frame in range(20):
                self.frame = frame
                self.redraw()
                await asyncio.sleep(0.25)
        finally:
            if self.animation_task is task:
                self.animation_task = None
                self.show(return_message, return_state)

    async def _animate_complete(self):
        task = asyncio.current_task()
        try:
            while self.state == "complete":
                self.frame = (self.frame + 1) % 2
                self.redraw()
                await asyncio.sleep(0.45)
        finally:
            if self.animation_task is task:
                self.animation_task = None
                self.redraw()

    def paint_bubble(self, p, w):
        """The pet's line in a speech bubble above it, the tail pointing at its head."""
        lines = p.wrap(self.message or "", min(w - 24, 330) - 2 * self.PAD_X,
                       font(self.BUBBLE_FONT), 2)
        lines = [line for line in lines if line]
        if not lines:
            return
        t, f = self.t, font(self.BUBBLE_FONT)
        dark = t.get("dark")
        fill = t["card"] if dark else "#FFFFFF"
        edge = t.get("card_border", t["line"])
        bw = max(max(p.width(line, f) for line in lines) + 2 * self.PAD_X, 90)
        bh = len(lines) * self.LINE_H + 2 * self.PAD_Y
        vx, vy, vw, vh = self.pet_visible or (w * 0.3, self.TEXT_H, w * 0.4, 100)
        head = vx + vw * 0.4  # (the pets' heads are a little left of their middle)
        bx = min(max(head - bw / 2, 8), w - bw - 8)
        by = max(4, self.TEXT_H - self.TAIL - 4 - bh)
        bottom = by + bh
        tail_x = min(max(head, bx + 22), bx + bw - 22)
        tip = (tail_x - 4, bottom + self.TAIL)
        base = [(tail_x - 9, bottom - 1), (tail_x + 7, bottom - 1)]
        p.polygon([base[0], tip, base[1]], fill, stroke=edge, width=1.5)
        p.rect(bx, by, bw, bh, fill, 16)
        p.outline(bx, by, bw, bh, edge, 16, 1.5)
        # (cover the outline where the tail joins the bubble)
        p.polygon([(tail_x - 7.5, bottom - 3), (tail_x + 5.5, bottom - 3),
                   (tail_x + 4.5, bottom + 1.5), (tail_x - 6.5, bottom + 1.5)], fill)
        color = t["sub"] if not dark else t["title"]
        top = by + self.PAD_Y + self.LINE_H / 2
        for i, line in enumerate(lines):
            p.text(line, bx + bw / 2, top + i * self.LINE_H, color, f, center=True)

    def paint(self, p, w, h):
        t = self.t
        # the pet, centred below its speech bubble (painted last, once we know where
        # the pet's head is)
        top = self.TEXT_H
        cat_h = h - top - 4
        cat_w = min(w * 0.8, cat_h * 1.15)
        cat_x, cat_y = (w - cat_w) / 2, top
        state = "normal" if self.petting is not None else self.state
        name, img = assets.pet_image(self.pet_name, state, t.get("dark"))
        # (the pets' scale was set for the old layout beside a thought bubble; here the
        # pet has the middle of the page to itself, so it's drawn bigger)
        scale = min(1.0, assets.pet_scale(self.pet_name, state) * 1.25)
        art_w, art_h = cat_w * scale, cat_h * scale
        art_x, art_y = cat_x + (cat_w - art_w) / 2, cat_y + (cat_h - art_h) / 2
        pet_x, pet_y, pet_w, pet_h = art_x, art_y, art_w, art_h
        if img is not None:
            pet_x, pet_y, pet_w, pet_h = _fit_image_rect(img.size, art_x, art_y, art_w, art_h)
            if state == "happy":  # line the pat picture up with the normal one
                normal_name, normal_img = assets.pet_image(self.pet_name, "normal", t.get("dark"))
                normal_bounds = assets.PET_VISIBLE_BOUNDS.get(normal_name)
                happy_bounds = assets.PET_VISIBLE_BOUNDS.get(name)
                if normal_img is not None and normal_bounds and happy_bounds:
                    nx, ny, nw, nh = _fit_image_rect(normal_img.size, art_x, art_y, art_w, art_h)
                    left, top_, right, bottom = normal_bounds
                    target = (nx + left * nw, ny + top_ * nh,
                              (right - left) * nw, (bottom - top_) * nh)
                    pet_x, pet_y, pet_w, pet_h = _align_image_visible_bounds(happy_bounds, target)
            self.pet_rect = (pet_x, pet_y, pet_w, pet_h)
            bounds = assets.PET_VISIBLE_BOUNDS.get(name) or (0, 0, 1, 1)
            self.pet_visible = (pet_x + bounds[0] * pet_w, pet_y + bounds[1] * pet_h,
                                (bounds[2] - bounds[0]) * pet_w, (bounds[3] - bounds[1]) * pet_h)
            if self.hide_pet:
                pass
            elif self.petting is not None:
                self._paint_petted(p)
            else:
                p.c.draw_image(img, pet_x, pet_y, pet_w, pet_h)
        else:
            draw_missing(p, art_x, art_y, art_w, art_h, name, t["sub"])

        if self.state == "happy" and self.petting is None:
            heart = assets.pet_effect(self.pet_name, "heart")
            if heart is not None:
                size = min(72, cat_w * 0.3)
                progress = self.frame / 19
                p.c.draw_image(heart, pet_x + pet_w * 0.77 - size * 0.25 + progress * 8,
                               pet_y + pet_h * 0.02 - size * 0.12 - progress * 26, size, size)
        elif self.state == "complete" and self.petting is None:
            star1 = assets.pet_effect(self.pet_name, "star1")
            star2 = assets.pet_effect(self.pet_name, "star2")
            if star1 is not None and star2 is not None:
                size = min(78, cat_w * 0.32)
                upper_left = star1 if self.frame % 2 == 0 else star2
                lower_right = star2 if self.frame % 2 == 0 else star1
                # around the pet, not on it: by its head (upper left) and its tail (right)
                vx, vy, vw, vh = self.pet_visible or (art_x, art_y, art_w, art_h)
                size = min(size, vw * 0.3)
                draw_fitted(p, upper_left, vx - size * 0.85, vy - size * 0.1, size, size)
                draw_fitted(p, lower_right, vx + vw - size * 0.05, vy + vh * 0.5, size, size)
        self.paint_bubble(p, w)

    def _paint_petted(self, p):
        """Frame self.petting of the playing clip, its pet lined up on the normal one."""
        info, frames = getattr(self, "clip", None) or assets.petted_frames(self.pet_name)
        img = assets.image(frames[min(self.petting, len(frames) - 1)])
        if img is None or not self.pet_visible:
            return
        l, t, r, b = info["pet"]  # frame 0's pet inside the frame, 0..1
        fw, fh = img.size
        vx, vy, vw, vh = self.pet_visible
        s = vw / ((r - l) * fw)  # the petted pet as wide as the normal one...
        x, y = vx - l * fw * s, vy + vh - b * fh * s  # ...and standing on the same spot
        p.c.draw_image(img, x, y, fw * s, fh * s)
