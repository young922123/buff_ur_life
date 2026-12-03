"""設定頁的元件（設計稿第 25、26 頁）：灰色圓角列 + 開關 / 下拉 / 鉛筆，圓形的寵物和主題選擇。

Everything is drawn on a canvas (via widgets.Drawn) so the rounded rows, toggles and round
pictures look the same on every platform.
"""

import math

from . import assets
from .widgets import Drawn, draw_missing, font

ROW_H = 56
ON_GREEN = "#A8B795"  # toggle on (the design's green)
OFF_GREY = "#B4B4B8"  # toggle off
DANGER = "#C0392B"


def row_colors(t):
    """(row background, text) for the grey pills on this theme."""
    if t.get("dark"):
        return t["card"], t["title"]
    return "#EBEBEB", "#111111"


def draw_pencil(p, cx, cy, size, color):
    """The design's little pencil (edit) icon."""
    s = size / 2
    body = [(cx - s * 0.75, cy + s * 0.55), (cx + s * 0.45, cy - s * 0.65),
            (cx + s * 0.75, cy - s * 0.35), (cx - s * 0.45, cy + s * 0.85)]
    p.polyline(body + [body[0]], color, 1.6)
    p.line(cx + s * 0.25, cy - s * 0.45, cx + s * 0.55, cy - s * 0.15, color, 1.6)
    p.polyline([(cx - s * 0.75, cy + s * 0.55), (cx - s * 0.9, cy + s * 0.95),
                (cx - s * 0.45, cy + s * 0.85)], color, 1.6)


def draw_in_circle(p, img, cx, cy, r, fill=0.82):
    """Draw `img` fitted inside the circle (no cropping: canvas clipping isn't reliable)."""
    iw, ih = img.size
    s = min(2 * r * fill / iw, 2 * r * fill / ih)
    p.c.draw_image(img, cx - iw * s / 2, cy - ih * s / 2, iw * s, ih * s)


def _hill(p, cx, cy, r, top, color, steps=24):
    """Fill the part of the circle below the curve y = top(x) (a hill that stays round)."""
    upper, lower = [], []
    for i in range(steps + 1):
        x = cx - r + 2 * r * i / steps
        half = math.sqrt(max(r * r - (x - cx) ** 2, 0))
        y_top, y_bottom = max(top(x), cy - half), cy + half
        if y_top < y_bottom:
            upper.append((x, y_top))
            lower.append((x, y_bottom))
    if len(upper) > 1:
        p.polygon(upper + lower[::-1], color)


def draw_landscape(p, cx, cy, r):
    """The design's placeholder picture: sky, a cloud and green hills, in a circle."""
    p.circle(cx, cy, r, "#D9F0FB")
    p.circle(cx, cy - r * 0.25, r * 0.7, "#E6F6FD")
    p.circle(cx - r * 0.12, cy - r * 0.5, r * 0.2, "#FFFFFF")
    p.circle(cx + r * 0.12, cy - r * 0.56, r * 0.25, "#FFFFFF")
    p.rect(cx - r * 0.42, cy - r * 0.52, r * 0.84, r * 0.2, "#FFFFFF", r * 0.1)
    _hill(p, cx, cy, r, lambda x: cy + r * 0.3 - r * 0.12 * math.cos((x - cx) / r * 1.6),
          "#C8E08A")
    _hill(p, cx, cy, r, lambda x: cy + r * 0.48 + r * 0.16 * ((x - cx) / r) ** 2 * -1
          + r * 0.1 * (x - cx) / r, "#89A80A")


class SettingRow(Drawn):
    """Grey rounded row with a label on the left; subclasses draw the right side."""

    def __init__(self, t, label, height=ROW_H, center=False):
        super().__init__(t, height=height)
        self.label, self.center = label, center

    RIGHT = 24  # room the right-hand control needs

    def paint(self, p, w, h):
        bg, ink = row_colors(self.t)
        p.rect(1, 2, w - 2, ROW_H - 4, bg, (ROW_H - 4) / 2)
        if self.center:
            room = w - 2 * self.RIGHT - 8
        else:
            # the label gets what it needs, leaving at least 70 px for a value if there is one
            room = w - 26 - self.RIGHT - (70 if getattr(self, "value", "") else 0)
        # a label too long for one line takes two (a bit smaller) instead of being cut off
        f = font(15)
        lines = p.wrap(self.label, room, f, 1)
        if p.width(self.label, f) > room:
            f = font(13)
            lines = p.wrap(self.label, room, f, 2)
        y = ROW_H / 2 - (len(lines) - 1) * 9
        for line in lines:
            if self.center:
                p.text(line, w / 2, y, ink, f, center=True)
            else:
                p.text(line, 26, y, ink, f)
            y += 18
        self.label_end = w / 2 if self.center else 26 + max(p.width(x, f) for x in lines)
        self.paint_right(p, w, ink)

    def paint_right(self, p, w, ink):
        pass


class ToggleRow(SettingRow):
    """「每天提醒我」 ⬤— : tap anywhere on the row to flip it."""

    RIGHT = 100

    def __init__(self, t, label, value, on_change):
        super().__init__(t, label)
        self.value, self.on_change = bool(value), on_change

    def paint_right(self, p, w, ink):
        tw, th = 58, 30
        x, y = w - 22 - tw, (ROW_H - th) / 2
        p.rect(x, y, tw, th, ON_GREEN if self.value else OFF_GREY, th / 2)
        knob = x + tw - th / 2 if self.value else x + th / 2
        p.circle(knob, ROW_H / 2, th / 2 - 4, "#FFFFFF")

    def press(self, x, y):
        self.value = not self.value
        self.redraw()
        self.on_change(self.value)


class ValueRow(SettingRow):
    """Label + current value + an icon on the right ("pencil", "chevron" or None)."""

    def __init__(self, t, label, value="", icon="pencil", on_press=None, center=False,
                 danger=False):
        super().__init__(t, label, center=center)
        self.value, self.icon, self.on_tap, self.danger = value, icon, on_press, danger
        self.RIGHT = 62 if icon else 24

    def set_value(self, value):
        self.value = value
        self.redraw()

    def paint(self, p, w, h):
        if self.danger:  # red label for destructive rows
            bg, _ = row_colors(self.t)
            p.rect(1, 2, w - 2, ROW_H - 4, bg, (ROW_H - 4) / 2)
            f = font(15)
            p.text(self.label, w / 2, ROW_H / 2, DANGER, f, center=True)
            return
        super().paint(p, w, h)

    def paint_right(self, p, w, ink):
        right = w - 24
        if self.icon == "pencil":
            draw_pencil(p, right - 12, ROW_H / 2, 22, ink)
            right -= 34
        elif self.icon == "chevron":
            p.polygon([(right - 22, ROW_H / 2 - 6), (right, ROW_H / 2 - 6),
                       (right - 11, ROW_H / 2 + 8)], ON_GREEN)
            right -= 34
        if self.value and not self.center:
            f = font(13)
            room = right - self.label_end - 14  # whatever is left between label and icon
            p.text(p.fit(str(self.value), room, f), right, ROW_H / 2, self.t["sub"], f,
                   right=True)

    def press(self, x, y):
        if self.on_tap:
            self.on_tap()


class ChoiceRow(ValueRow):
    """A ▼ row: tap to open the choices as chips under it, tap a chip to pick it.

    The chips sit in a fixed grid (COLS per line), so the row's open height never depends
    on its width — a height that follows the width can feed back through the page's
    scroll bar (taller -> scroll bar -> narrower -> different height ...) and hang.
    """

    CHIP_H, CHIP_GAP, COLS = 34, 8, 6

    def __init__(self, t, label, options, current, on_change, fmt=str):
        self.options, self.current, self.on_change, self.fmt = list(options), current, on_change, fmt
        self.open = False
        self.chips = []  # (x0, y0, x1, y1, option)
        super().__init__(t, label, fmt(current), icon="chevron")

    def open_height(self):
        rows = math.ceil(len(self.options) / self.COLS)
        return ROW_H + 6 + rows * (self.CHIP_H + self.CHIP_GAP) + 4

    def paint(self, p, w, h):
        super().paint(p, w, h)
        self.chips = []
        if not self.open:
            return
        bg, ink = row_colors(self.t)
        f = font(13)
        cw = (w - 36 - (self.COLS - 1) * self.CHIP_GAP) / self.COLS
        for i, opt in enumerate(self.options):
            x0 = 18 + (i % self.COLS) * (cw + self.CHIP_GAP)
            y0 = ROW_H + 6 + (i // self.COLS) * (self.CHIP_H + self.CHIP_GAP)
            chosen = opt == self.current
            p.rect(x0, y0, cw, self.CHIP_H, ON_GREEN if chosen else bg, self.CHIP_H / 2)
            p.text(p.fit(self.fmt(opt), cw - 8, f), x0 + cw / 2, y0 + self.CHIP_H / 2,
                   "#FFFFFF" if chosen else ink, f, center=True)
            self.chips.append((x0, y0, x0 + cw, y0 + self.CHIP_H, opt))

    def set_open(self, value):
        self.open = value
        self.canvas.style.height = self.open_height() if value else ROW_H
        self.redraw()

    def press(self, x, y):
        if y <= ROW_H:
            self.set_open(not self.open)
            return
        for x0, y0, x1, y1, opt in self.chips:
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.current = opt
                self.value = self.fmt(opt)
                self.set_open(False)
                self.on_change(opt)
                return


class CirclePicker(Drawn):
    """Grey rounded box with round choices (pets / themes); tap one to pick it.

    draw_item(p, cx, cy, r, item) draws one choice inside its circle. Fixed PER_ROW grid
    with a fixed cell height, so the height doesn't depend on the width (see ChoiceRow).
    """

    PER_ROW, CELL_H, R = 6, 74, 28

    def __init__(self, t, items, selected, on_select, draw_item):
        rows = math.ceil(len(items) / self.PER_ROW)
        super().__init__(t, height=rows * self.CELL_H + 12)
        self.items, self.selected = list(items), selected
        self.on_select, self.draw_item = on_select, draw_item
        self.spots = []  # (cx, cy, r, item)

    def paint(self, p, w, h):
        bg, _ = row_colors(self.t)
        p.rect(1, 1, w - 2, h - 2, bg, min(40, h / 2))
        cell_w = (w - 24) / self.PER_ROW
        r = min(self.R, cell_w * 0.42)
        self.spots = []
        for i, item in enumerate(self.items):
            cx = 12 + cell_w * (i % self.PER_ROW + 0.5)
            cy = 6 + self.CELL_H * (i // self.PER_ROW + 0.5)
            self.draw_item(p, cx, cy, r, item)  # draws inside the circle, no cropping needed
            if item == self.selected:
                p.arc(cx, cy, r + 4, 0, 2 * math.pi, ON_GREEN, 3.5)
            self.spots.append((cx, cy, r, item))

    def press(self, x, y):
        for cx, cy, r, item in self.spots:
            if (x - cx) ** 2 + (y - cy) ** 2 <= (r + 6) ** 2:
                if item != self.selected:
                    self.selected = item
                    self.redraw()
                    self.on_select(item)
                return


class PetPicker(CirclePicker):
    """The 我的毛孩 choice: one big round picture per pet, side by side and centred, with
    its name underneath. Tapping anywhere in a pet's column picks it."""

    R, CELL_H, LABEL_H = 58, 150, 26

    def __init__(self, t, items, selected, on_select, draw_item):
        Drawn.__init__(self, t, height=self.CELL_H + self.LABEL_H)
        self.items, self.selected = list(items), selected
        self.on_select, self.draw_item = on_select, draw_item
        self.spots = []  # (x0, x1, item): each pet's tappable column

    def paint(self, p, w, h):
        bg, text = row_colors(self.t)
        p.rect(1, 1, w - 2, h - 2, bg, 40)
        n = max(len(self.items), 1)
        cell_w = min((w - 24) / n, 3.2 * self.R)
        x0 = (w - cell_w * n) / 2
        r = min(self.R, cell_w * 0.4)
        cy = 12 + self.CELL_H / 2
        self.spots = []
        for i, item in enumerate(self.items):
            cx = x0 + cell_w * (i + 0.5)
            self.draw_item(p, cx, cy, r, item)
            selected = item == self.selected
            if selected:
                p.arc(cx, cy, r + 5, 0, 2 * math.pi, ON_GREEN, 4.5)
            p.text(assets.PETS.get(item, {}).get("label", item), cx, cy + r + 24,
                   text, font(13, selected), center=True)
            self.spots.append((x0 + cell_w * i, x0 + cell_w * (i + 1), item))

    def press(self, x, y):
        for left, right, item in self.spots:
            if left <= x < right:
                if item != self.selected:
                    self.selected = item
                    self.redraw()
                    self.on_select(item)
                return


class AvatarView(Drawn):
    """The big round picture at the top with a pencil badge (tap to choose a picture)."""

    R = 64

    def __init__(self, t, image, on_edit):
        super().__init__(t, height=self.R * 2 + 12)
        self.image, self.on_edit = image, on_edit

    def paint(self, p, w, h):
        cx, cy, r = w / 2, self.R + 4, self.R
        if self.image is not None:
            p.circle(cx, cy, r, "#FFFFFF" if not self.t.get("dark") else self.t["card"])
            draw_in_circle(p, self.image, cx, cy, r, fill=0.7)  # fits inside the circle
            p.arc(cx, cy, r, 0, 2 * math.pi, row_colors(self.t)[0], 6)
        else:
            draw_landscape(p, cx, cy, r)
        bx, by = cx + r * 0.72, cy + r * 0.72
        p.circle(bx, by, 22, "#EBEBEB" if not self.t.get("dark") else self.t["card"])
        draw_pencil(p, bx, by, 22, row_colors(self.t)[1])

    def press(self, x, y):
        self.on_edit()


def draw_pet(t, pet_name):
    """draw_item for the pet picker: the pet's picture inside the circle."""
    def draw(p, cx, cy, r, item):
        p.circle(cx, cy, r, "#FFFFFF" if not t.get("dark") else "#6F78A0")
        _, img = assets.pet_image(item, "normal", t.get("dark"))
        if img is None:
            draw_missing(p, cx - r, cy - r, 2 * r, 2 * r, item, t["sub"])
            return
        draw_in_circle(p, img, cx, cy, r)
    return draw


def draw_theme(themes):
    """draw_item for the theme picker: a little palette of that theme's colours."""
    def draw(p, cx, cy, r, name):
        th = themes.get(name)
        p.circle(cx, cy, r, th["bg"])
        _hill(p, cx, cy, r, lambda x: cy - r * 0.1 - (x - cx) * 0.25, th["pill"])
        p.arc(cx, cy, r, 0, 2 * math.pi, "#CFCFCF", 1.0)  # so a white theme still shows
        p.circle(cx - r * 0.32, cy - r * 0.3, r * 0.26, th["accent"])
        p.circle(cx + r * 0.3, cy + r * 0.38, r * 0.2, th["seg_on"])
    return draw
