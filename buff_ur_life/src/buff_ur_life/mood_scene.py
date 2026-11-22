"""情緒頁的小動畫：好情緒 = 玻璃罐裡的彈珠，壞情緒 = 揉成紙團丟進垃圾桶。

MoodScene draws one of two scenes (resources/mood/, from tools/prepare_mood_art.py):

* "jar":   the glass jar with one marble per saved good memory, stacked from the
           bottom; drop_marble() lets a new one fall in through the neck and bounce.
* "trash": the trash can; throw_paper() sends a crumpled paper ball in an arc into it
           (the ball tumbles: the two paper drawings alternate) and the can wobbles.
"""

import asyncio
import math
import random

from . import assets
from .widgets import Drawn, draw_fitted

MARBLES = [f"mood/marble_{i}.png" for i in range(1, 5)]
PAPERS = ["mood/paper_1.png", "mood/paper_2.png"]
# inside of the jar's body, as fractions of the jar picture (left, top, right, bottom)
JAR_INSIDE = (0.08, 0.22, 0.92, 0.95)
PER_ROW = 5


class MoodScene(Drawn):
    HEIGHT = 250
    DROP_TIME = 0.55  # s a marble falls
    BOUNCE_TIME = 0.18
    THROW_TIME = 0.8  # s the paper flies

    def __init__(self, t):
        super().__init__(t, height=self.HEIGHT)
        self.mode = "jar"
        self.count = 0  # marbles in the jar
        self.falling = None  # (index, y) of the marble being dropped
        self.paper = None  # (x, y, picture) of the flying paper ball, inside=hidden
        self.wobble = 0.0
        self.task = None

    def show(self, mode, count=0):
        self.mode, self.count = mode, count
        if self.task is None:
            self.redraw()

    # ---------------------------------------------------------------- geometry

    def _jar_box(self, w, h):
        img = assets.image("mood/jar.png")
        ih = h - 16
        iw = ih * img.size[0] / img.size[1] if img else ih * 0.78
        return (w - iw) / 2, 8, iw, ih

    def _slots(self, w, h):
        """Where marbles sit, bottom row first (rows of 5 and 4, packed like real ones)."""
        jx, jy, jw, jh = self._jar_box(w, h)
        l, t, r, b = JAR_INSIDE
        x0, y0, x1, y1 = jx + l * jw, jy + t * jh, jx + r * jw, jy + b * jh
        radius = (x1 - x0) / (2 * PER_ROW)
        slots, row = [], 0
        while True:
            y = y1 - radius - row * radius * 1.72
            if y - radius < y0:
                break
            n = PER_ROW if row % 2 == 0 else PER_ROW - 1
            start = x0 + radius + (0 if row % 2 == 0 else radius)
            for j in range(n):
                k = len(slots)
                jitter = random.Random(k)  # the same little offsets every time
                slots.append((start + j * 2 * radius + jitter.uniform(-1, 1) * radius * 0.12,
                              y + jitter.uniform(-1, 1) * radius * 0.08))
            row += 1
        return slots, radius, (jx + jw / 2, jy)

    @staticmethod
    def _marble(k):
        return MARBLES[random.Random(k * 31 + 7).randrange(len(MARBLES))]

    def _can_box(self, w, h):
        img = assets.image("mood/trashcan.png")
        ih = h * 0.66
        iw = ih * img.size[0] / img.size[1] if img else ih * 0.73
        return w * 0.62 - iw / 2, h - ih - 8, iw, ih

    # ---------------------------------------------------------------- painting

    def paint(self, p, w, h):
        if self.mode == "jar":
            self._paint_jar(p, w, h)
        else:
            self._paint_trash(p, w, h)

    def _paint_jar(self, p, w, h):
        slots, radius, _ = self._slots(w, h)
        shown = min(self.count, len(slots))
        for k in range(shown):
            if self.falling is not None and k == self.falling[0]:
                continue
            x, y = slots[k]
            self._draw(p, self._marble(k), x, y, radius)
        if self.falling is not None and self.falling[0] < len(slots):
            k, fy = self.falling
            self._draw(p, self._marble(k), slots[k][0], fy, radius)
        jar = assets.image("mood/jar.png")
        if jar is not None:  # the glass in front of the marbles
            draw_fitted(p, jar, *self._jar_box(w, h))

    def _paint_trash(self, p, w, h):
        cx, cy, cw, ch = self._can_box(w, h)
        cx += math.sin(self.wobble * 40) * 3 * self.wobble  # wobble after a hit
        paper = self.paper
        if paper is not None and paper[3]:  # already inside: behind the can
            self._draw(p, paper[2], paper[0], paper[1], ch * 0.16)
        can = assets.image("mood/trashcan.png")
        if can is not None:
            draw_fitted(p, can, cx, cy, cw, ch)
        if paper is not None and not paper[3]:
            self._draw(p, paper[2], paper[0], paper[1], ch * 0.16)

    @staticmethod
    def _draw(p, name, cx, cy, r):
        img = assets.image(name)
        if img is not None:
            draw_fitted(p, img, cx - r, cy - r, 2 * r, 2 * r)

    # ---------------------------------------------------------------- animations

    def _start(self, coro):
        if self.task is not None:
            self.task.cancel()
        self.task = asyncio.ensure_future(coro)

    def drop_marble(self):
        """A new marble (the last one, self.count - 1) falls into the jar."""
        self._start(self._drop())

    async def _drop(self):
        loop = asyncio.get_running_loop()
        w, h = self.size
        slots, radius, (neck_x, neck_y) = self._slots(w, h)
        k = self.count - 1
        if not (0 <= k < len(slots)):  # jar full: nothing to animate
            self.task = None
            self.redraw()
            return
        start_y, end_y = neck_y - radius * 2, slots[k][1]
        try:
            t0 = loop.time()
            while (s := (loop.time() - t0) / self.DROP_TIME) < 1:
                self.falling = (k, start_y + (end_y - start_y) * s * s)  # speeding up
                self.redraw()
                await asyncio.sleep(1 / 60)
            t0 = loop.time()
            while (s := (loop.time() - t0) / self.BOUNCE_TIME) < 1:
                self.falling = (k, end_y - math.sin(math.pi * s) * radius * 0.5)  # small hop
                self.redraw()
                await asyncio.sleep(1 / 60)
        finally:
            self.falling = None
            self.task = None
            self.redraw()

    def throw_paper(self):
        self._start(self._throw())

    async def _throw(self):
        loop = asyncio.get_running_loop()
        w, h = self.size
        cx, cy, cw, ch = self._can_box(w, h)
        x0, y0 = w * 0.12, h * 0.72  # from the lower left...
        x1, y1 = cx + cw / 2, cy + ch * 0.08  # ...into the opening
        peak = 18
        try:
            t0 = loop.time()
            while (s := (loop.time() - t0) / self.THROW_TIME) < 1:
                x = x0 + (x1 - x0) * s
                # a parabola through the start, the peak and the opening
                y = (1 - s) ** 2 * y0 + 2 * (1 - s) * s * (2 * peak - (y0 + y1) / 2) + s * s * y1
                picture = PAPERS[int(s * 10) % 2]  # tumbling
                self.paper = (x, y, picture, False)
                self.redraw()
                await asyncio.sleep(1 / 60)
            t0 = loop.time()
            while (s := (loop.time() - t0) / 0.35) < 1:  # drops in, the can wobbles
                self.paper = (x1, y1 + s * ch * 0.4, PAPERS[0], True)
                self.wobble = 1 - s
                self.redraw()
                await asyncio.sleep(1 / 60)
        finally:
            self.paper, self.wobble, self.task = None, 0.0, None
            self.redraw()
