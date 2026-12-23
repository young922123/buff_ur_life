"""Windows: the running desktop pet floats over the page instead of taking its own row.

Toga can't stack widgets on top of each other, so the cat lives in a tiny borderless
window owned by the main window. Everything in it that has the theme's background colour
is see-through (TransparencyKey), so only the cat and its shadow show, standing on the
nav bar's top edge — no extra row, so it never pushes the schedule out of view. It
follows the main window when it moves or resizes, hides when it is minimized, never
takes focus. Between pages it plays the hop animation (the pet's hop/ folder: sit -> run
-> sit; mirrored when going to the previous page) and rests sitting.

The window always covers the main window's whole content area (all see-through but the
cat) and the cat is drawn at its place inside it. It used to be cat-sized and was moved
and resized on every frame of the roll -- and a see-through window shows its new area
black until it has repainted, so black blocks flashed during the roll.

It isn't shown on the home page (the big cat is there). Leaving the home page, the big
cat rolls down into the corner: the roll animation (the pet's roll/ folder) plays while the
window travels from the big cat to the bottom-left; going back home it plays in reverse
into the big cat. Both come from tools/extract_transform_frames.py; each pet (cat, dog)
has its own, see assets.PETS. The animations follow the pet chosen in the settings.
"""

import asyncio
import ctypes
import math

from . import assets
from .widgets import DesktopPet


def supported(app):
    return app.main_window._impl.__class__.__module__.startswith("toga_winforms")


def _bitmap(path):
    """Load a picture fully into memory (Bitmap(path) would keep the file locked while
    the app runs, so the frames couldn't be re-extracted)."""
    from System.Drawing import Bitmap
    from System.IO import File, MemoryStream

    return Bitmap(MemoryStream(File.ReadAllBytes(str(path))))


def _mirrored(bitmap):
    from System.Drawing import RotateFlipType

    copy = bitmap.Clone()
    copy.RotateFlip(RotateFlipType.RotateNoneFlipX)
    return copy


def load_pet_frames(pet_name, load, mirror):
    """The hop frames {"left": [...], "right": [...]}, roll frames (likewise; the roll art
    faces right, the mirrored copy rolls home from a pet sitting facing left) and the roll's
    frames.json of a pet, each picture loaded with `load(path)` / mirrored with `mirror`."""
    hop = {facing: [load(p) for p in assets.move_frame_paths(facing, pet_name)]
           for facing in ("left", "right")}
    info, paths = assets.roll_info(pet_name)
    right = [load(p) for p in paths]
    return hop, {"right": right, "left": [mirror(b) for b in right]}, info


def _flip_box(box, facing):
    """A cat's (l, t, r, b) box inside its picture, for the mirrored picture if facing left."""
    l, t, r, b = box
    return (1 - r, t, 1 - l, b) if facing == "left" else (l, t, r, b)


class PetOverlay:
    RUN_TIME = DesktopPet.RUN_TIME  # one hop; the app sets it (app.RUN_TIME)
    SIZE = 120  # logical px, same as the old pet row
    UNMIRROR_AT = 4  # rolling home mirrored: frames below this play unmirrored
    TRANSFORM_FRAME = 0.075  # s per roll frame (the GIF is 0.1 s; a little faster)

    def __init__(self, app, t):
        from System.Drawing import Size
        from System.Windows.Forms import Form, FormBorderStyle, FormStartPosition

        self.app = app
        self.window = app.main_window._impl
        self.anchor = None
        self.facing, self.frame, self.run_start, self.task = "right", 0, 0.0, None
        self.loaded = {}  # pet name -> (hop frames, roll frames, roll info)
        self.pet_name = None
        self.set_pet(app.store.settings["pet"])
        self.roll_facing = "right"
        self.transform_index = None  # frame shown while transforming, else None
        self.transform_rect = None  # (x, y, w, h) on screen of that frame meanwhile
        self.transform_task = None
        self.shown = False
        self.pet_view = None  # the home page's PetView, hidden while we stand in for it

        form = self.form = Form()
        form.FormBorderStyle = getattr(FormBorderStyle, "None")  # `None` is a Python keyword
        form.ShowInTaskbar = False
        form.StartPosition = FormStartPosition.Manual
        scale = self.window.scale_in
        self.rest_size = Size(scale(self.SIZE * 1.25), scale(self.SIZE))  # the sitting cat's box
        form.Size = self.rest_size  # (until _follow covers the main window with it)
        self._double_buffer(form)
        form.Paint += self._paint
        self.set_theme(t)

        main = self.window.native
        main.LocationChanged += self._follow
        main.SizeChanged += self._follow

    @staticmethod
    def _double_buffer(form):
        """Form.DoubleBuffered is protected; set it through reflection (no flicker)."""
        import clr
        from System.Reflection import BindingFlags
        from System.Windows.Forms import Control

        prop = clr.GetClrType(Control).GetProperty(
            "DoubleBuffered", BindingFlags.NonPublic | BindingFlags.Instance)
        prop.SetValue(form, True, None)

    # ---------------------------------------------------------------- setup

    def set_pet(self, pet_name):
        """Use this pet's animations (the one chosen in the settings)."""
        pet_name = assets.pet_key(pet_name)
        if pet_name == self.pet_name:
            return
        if pet_name not in self.loaded:
            self.loaded[pet_name] = load_pet_frames(pet_name, _bitmap, _mirrored)
        self.pet_name = pet_name
        self.frames, self.roll, self.info = self.loaded[pet_name]
        self.frame = 0
        if hasattr(self, "form"):  # (not yet when called from __init__)
            self.form.Invalidate()

    def set_theme(self, t):
        from System.Drawing import ColorTranslator

        self.t = t
        key = ColorTranslator.FromHtml(t["bg"])
        self.form.BackColor = key
        self.form.TransparencyKey = key  # bg-coloured pixels are see-through
        self.form.Invalidate()

    def attach(self, anchor_canvas, pet_view):
        """Stand on top of `anchor_canvas` (the nav bar); `pet_view` is the home cat."""
        self.pet_view = pet_view
        self.set_pet(pet_view.pet_name)
        native = anchor_canvas._impl.native
        if self.anchor is not native:
            if self.anchor is not None:
                self.anchor.LocationChanged -= self._follow
                self.anchor.SizeChanged -= self._follow
            native.LocationChanged += self._follow
            native.SizeChanged += self._follow
            self.anchor = native
        self._follow()

    def _hwnd(self):
        return ctypes.c_void_p(self.form.Handle.ToInt64())

    def start(self, shown):
        """Create the window (after the main window is up); `shown` = not on the home page."""
        main = self.window.native
        self.form.Owner = main  # stays above the app, minimizes with it, closes with it
        user32 = ctypes.windll.user32
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x80
        # click-through: a click on the pet goes to the page underneath (it used to
        # swallow clicks on whatever it was standing over, e.g. the pet picker)
        WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
        style = user32.GetWindowLongW(self._hwnd(), GWL_EXSTYLE)
        user32.SetWindowLongW(self._hwnd(), GWL_EXSTYLE,
                              style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
                              | WS_EX_LAYERED | WS_EX_TRANSPARENT)
        self._follow()
        self.form.Show()
        main.Activate()
        self.set_shown(shown)

    def set_shown(self, shown):
        """Show / hide without ever taking the focus from the main window."""
        SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
        if self.form.IsHandleCreated:
            ctypes.windll.user32.ShowWindow(self._hwnd(), SW_SHOWNOACTIVATE if shown else SW_HIDE)
        self.shown = shown

    def _rest_location(self):
        from System.Drawing import Point

        top_left = self.anchor.PointToScreen(Point(0, 0))
        return Point(top_left.X, top_left.Y - self.rest_size.Height + 6)

    def _area(self):
        """Where the window is, on screen: over the main window's whole content area."""
        main = self.window.native
        return main.RectangleToScreen(main.ClientRectangle)

    def _follow(self, *args):
        if self.anchor is None or not self.anchor.IsHandleCreated:
            return
        area = self._area()
        if self.form.Bounds != area:  # (only when the main window moved / was resized)
            self.form.Bounds = area
        self.form.Invalidate()

    def _local(self, x, y):
        """A point on screen -> in the window."""
        return x - self.form.Left, y - self.form.Top

    def _invalidate(self, *rects):
        """Repaint just these screen rects (x, y, w, h) of the window (a whole-window
        repaint every frame would be slow: the window is as big as the app)."""
        from System.Drawing import Rectangle

        for x, y, w, h in rects:
            lx, ly = self._local(x, y)
            self.form.Invalidate(Rectangle(int(lx) - 2, int(ly) - 2, int(w) + 5, int(h) + 5))

    def _rest_rect(self):
        loc = self._rest_location()
        return (loc.X, loc.Y, self.rest_size.Width, self.rest_size.Height)

    # ---------------------------------------------------------------- page changes

    def can_transform(self):
        return (self.roll["right"] and self.pet_view is not None
                and assets.pet_key(self.pet_view.pet_name) == self.pet_name
                and self.pet_view.pet_visible)

    def page_changed(self, old_home, new_home, step, shift_px=0):
        """Called by the app on every page change (before its slide starts).

        shift_px: how far (logical px) the home page will move during the slide, so the
        cat can fly to where the big cat will be once the slide is done.
        """
        self.stop_transform()
        if old_home == new_home:
            if not new_home:
                self.run(step)
            return
        if not self.can_transform():
            self.set_shown(not new_home)
            if not new_home:
                self.run(step)
            return
        out = old_home  # leaving home: big cat -> corner; else corner -> big cat
        self.transform_task = asyncio.ensure_future(self._transform(out, shift_px))

    def stop_transform(self):
        """Cut a running transform short and show the end state right away."""
        task, self.transform_task = self.transform_task, None
        if task is not None:
            task.cancel()
        self._end_transform()

    def _end_transform(self):
        if self.transform_index is None:
            return
        self.transform_index = None
        self.transform_rect = None
        self._follow()

    def _home_rect(self, shift_px):
        """Screen rect (x, y, w, h) of the big cat itself, after the page moves shift_px."""
        from System.Drawing import Point

        native = self.pet_view.canvas._impl.native
        origin = native.PointToScreen(Point(0, 0))
        scale = self.window.scale_in
        x, y, w, h = self.pet_view.pet_visible
        if "home" in self.info and self.pet_view.pet_rect:  # measured from the picture
            px, py, pw, ph = self.pet_view.pet_rect
            l, t, r, b = self.info["home"]
            x, y, w, h = px + l * pw, py + t * ph, (r - l) * pw, (b - t) * ph
        return (origin.X + scale(x + shift_px), origin.Y + scale(y), scale(w), scale(h))

    def _corner_rect(self, facing):
        """Screen rect of the sitting bottom cat itself (as _paint draws frame 0)."""
        loc, size = self._rest_location(), self.rest_size
        img = self.frames[facing][0]
        w, h = size.Width, size.Height
        ih = h - self.window.scale_in(8)
        iw = min(w, ih * img.Width / img.Height)
        ih = iw * img.Height / img.Width
        x0, y0 = loc.X + (w - iw) / 2, loc.Y + h - self.window.scale_in(6) - ih
        l, t, r, b = _flip_box(self.info.get("rest", self.info.get("run0", (0, 0, 1, 1))), facing)
        return (x0 + l * iw, y0 + t * ih, (r - l) * iw, (b - t) * ih)

    def _window_for(self, frame, cat_rect, facing):
        """Window bounds that put roll frame `frame`'s cat exactly on `cat_rect`."""
        l, t, r, b = _flip_box(self.info["frames"][frame], facing)
        x, y, w, h = cat_rect
        win_w, win_h = w / (r - l), h / (b - t)
        return (x - l * win_w, y - t * win_h, win_w, win_h)

    async def _transform(self, out, shift_px):
        # Leaving home the roll ends sitting facing right; going home it starts from the
        # corner cat as it is, so a cat facing left (after running left) rolls mirrored.
        facing = "right" if out else self.facing
        self.roll_facing = facing
        if out:
            self.facing, self.frame = "right", 0
        n = len(self.roll[facing])
        home = self._home_rect(shift_px)
        corner = self._corner_rect(facing)
        # window bounds at the start and at the end of the animation
        if out:
            a, b = self._window_for(0, home, facing), self._window_for(n - 1, corner, facing)
        else:
            # ends on frame 0 unmirrored, so it lands exactly on the big cat (see below)
            a, b = self._window_for(n - 1, corner, facing), self._window_for(0, home, "right")
        self.pet_view.set_pet_hidden(True)
        self.transform_index = 0 if out else n - 1
        self.transform_rect = a
        self.form.Invalidate()  # (clears the sitting cat when rolling home)
        self.set_shown(True)
        self.form.Update()
        loop = asyncio.get_running_loop()
        total = n * self.TRANSFORM_FRAME
        start = loop.time()
        try:
            while (k := (loop.time() - start) / total) < 1:
                index = min(int(k * n), n - 1)
                self.transform_index = index if out else n - 1 - index
                if not out and facing == "left":
                    # Rolling home from a cat facing left: start mirrored (matching the corner
                    # cat), then switch to the normal frames for the last few, while the cat
                    # is upside down / seen from the back, so it ends like the home picture.
                    self.roll_facing = "left" if self.transform_index >= self.UNMIRROR_AT else "right"
                e = (1 - math.cos(math.pi * k)) / 2  # ease in and out
                old, self.transform_rect = self.transform_rect, tuple(
                    p + (q - p) * e for p, q in zip(a, b))
                self._invalidate(old, self.transform_rect)
                self.form.Update()
                await asyncio.sleep(1 / 120)
        finally:
            # skip the clean-up if a newer page change cut this short: it owns the window now
            if self.transform_task in (None, asyncio.current_task()):
                self.transform_task = None
                self._end_transform()
                if not out:
                    self.set_shown(False)  # the big cat takes over again
                self.pet_view.set_pet_hidden(False)  # (leaving: home has slid away by now)

    # ---------------------------------------------------------------- animation

    def run(self, step):
        """Same as DesktopPet.run: > 0 runs right (next page), < 0 runs left."""
        self.facing = assets.run_facing(step)  # original frames (see assets)
        count = len(self.frames[self.facing])
        if not count:
            return
        self.run_start = asyncio.get_event_loop().time()  # a new page change restarts the run
        if self.task is None:
            self.task = asyncio.ensure_future(self._run(count))
        else:
            self.form.Invalidate()

    async def _run(self, count):
        """Play the hop over exactly RUN_TIME s, timed by the clock
        rather than by per-frame sleeps, which drift with the OS timer."""
        loop = asyncio.get_running_loop()
        try:
            while (k := (loop.time() - self.run_start) / self.RUN_TIME) < 1:
                frame = (min(int(k * count), count - 1) + 1) % count  # 1, 2, ... then 0 = sit
                if frame != self.frame:
                    self.frame = frame
                    self._invalidate(self._rest_rect())
                await asyncio.sleep(1 / 120)
        finally:
            self.task = None
            # sit in the original pose: the tail always on the same side, however it ran
            self.frame, self.facing = 0, assets.SIT_FACING
            self.form.Invalidate()

    def _paint(self, sender, event):
        from System.Drawing import ColorTranslator, SolidBrush
        from System.Drawing.Drawing2D import InterpolationMode, SmoothingMode

        g = event.Graphics
        g.InterpolationMode = InterpolationMode.HighQualityBicubic
        g.SmoothingMode = SmoothingMode.AntiAlias
        if self.transform_index is not None:  # the frame exactly on transform_rect
            x, y, w, h = self.transform_rect
            x, y = self._local(x, y)
            g.DrawImage(self.roll[self.roll_facing][self.transform_index],
                        float(x), float(y), float(w), float(h))
            return
        frames = self.frames[self.facing]
        if not frames or self.anchor is None:
            return
        # the sitting / hopping cat, in its box standing on the nav bar
        rx, ry, w, h = self._rest_rect()
        rx, ry = self._local(rx, ry)
        g.TranslateTransform(float(rx), float(ry))
        img = frames[self.frame % len(frames)]
        ih = h - self.window.scale_in(8)
        iw = min(w, ih * img.Width / img.Height)
        ih = iw * img.Height / img.Width
        shadow = SolidBrush(ColorTranslator.FromHtml(self.t["line"]))
        sw, sh = iw * 0.6, self.window.scale_in(7)
        g.FillEllipse(shadow, float((w - sw) / 2), float(h - self.window.scale_in(5) - sh / 2),
                      float(sw), float(sh))
        g.DrawImage(img, float((w - iw) / 2), float(h - self.window.scale_in(6) - ih),
                    float(iw), float(ih))
