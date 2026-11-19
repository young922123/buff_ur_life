"""Windows: the running desktop pet floats over the page instead of taking its own row.

Toga can't stack widgets on top of each other, so the cat lives in a tiny borderless
window owned by the main window. Everything in it that has the theme's background colour
is see-through (TransparencyKey), so only the cat and its shadow show, standing on the
nav bar's top edge. It follows the main window when it moves or resizes, hides when it
is minimized, never takes focus, and plays the same run animation as DesktopPet.
"""

import asyncio
import ctypes

from . import assets
from .widgets import DesktopPet


def supported(app):
    return app.main_window._impl.__class__.__module__.startswith("toga_winforms")


class PetOverlay:
    FRAME_TIME = DesktopPet.FRAME_TIME
    CYCLES = DesktopPet.CYCLES
    SIZE = 120  # logical px, same as the old pet row

    def __init__(self, app, t):
        from System.Drawing import Bitmap, Size
        from System.Windows.Forms import Form, FormBorderStyle, FormStartPosition

        self.app = app
        self.window = app.main_window._impl
        self.anchor = None
        self.facing, self.frame, self.frames_left, self.task = "right", 0, 0, None
        self.frames = {
            facing: [Bitmap(str(assets.path(f"pets/run/{facing}_{i}.png")))
                     for i in range(len(assets.run_frames(facing)))]
            for facing in ("left", "right")
        }

        form = self.form = Form()
        form.FormBorderStyle = getattr(FormBorderStyle, "None")  # `None` is a Python keyword
        form.ShowInTaskbar = False
        form.StartPosition = FormStartPosition.Manual
        scale = self.window.scale_in
        form.Size = Size(scale(self.SIZE * 1.25), scale(self.SIZE))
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

    def set_theme(self, t):
        from System.Drawing import ColorTranslator

        self.t = t
        key = ColorTranslator.FromHtml(t["bg"])
        self.form.BackColor = key
        self.form.TransparencyKey = key  # bg-coloured pixels are see-through
        self.form.Invalidate()

    def attach(self, anchor_canvas):
        """Stand on top of `anchor_canvas` (the nav bar), re-placing when it moves."""
        native = anchor_canvas._impl.native
        if self.anchor is not native:
            if self.anchor is not None:
                self.anchor.LocationChanged -= self._follow
                self.anchor.SizeChanged -= self._follow
            native.LocationChanged += self._follow
            native.SizeChanged += self._follow
            self.anchor = native
        self._follow()

    def show(self):
        main = self.window.native
        self.form.Owner = main  # stays above the app, minimizes with it, closes with it
        hwnd = self.form.Handle.ToInt64()
        user32 = ctypes.windll.user32
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x80
        style = user32.GetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE)
        user32.SetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE,
                              style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        self._follow()
        self.form.Show()
        main.Activate()

    def _follow(self, *args):
        from System.Drawing import Point

        if self.anchor is None or not self.anchor.IsHandleCreated:
            return
        top_left = self.anchor.PointToScreen(Point(0, 0))
        self.form.Location = Point(top_left.X, top_left.Y - self.form.Height + 6)

    # ---------------------------------------------------------------- animation

    def run(self, step):
        """Same as DesktopPet.run: > 0 runs right (next page), < 0 runs left."""
        self.facing = "right" if step > 0 else "left"
        count = len(self.frames[self.facing])
        if not count:
            return
        self.frames_left = count * self.CYCLES
        if self.task is None:
            self.task = asyncio.ensure_future(self._run(count))
        else:
            self.form.Invalidate()

    async def _run(self, count):
        try:
            while self.frames_left > 0:
                self.frame = (self.frame + 1) % count
                self.frames_left -= 1
                self.form.Invalidate()
                await asyncio.sleep(self.FRAME_TIME)
        finally:
            self.task = None
            self.frame = 0
            self.facing = "right"
            self.form.Invalidate()

    def _paint(self, sender, event):
        from System.Drawing import ColorTranslator, SolidBrush
        from System.Drawing.Drawing2D import InterpolationMode, SmoothingMode

        frames = self.frames[self.facing]
        if not frames:
            return
        g = event.Graphics
        g.InterpolationMode = InterpolationMode.HighQualityBicubic
        g.SmoothingMode = SmoothingMode.AntiAlias
        w, h = self.form.ClientSize.Width, self.form.ClientSize.Height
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
