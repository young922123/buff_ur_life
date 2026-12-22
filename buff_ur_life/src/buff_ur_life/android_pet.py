"""Android: the floating bottom cat, with the same roll / hop animations as on Windows.

Toga can't stack widgets, but Android's activity content is a FrameLayout, so the cat is
a pair of native ImageViews added on top of Toga's layout (they don't take touches, so
everything underneath still works). Same behaviour as pet_overlay.PetOverlay:

* not shown on the home page (the big cat is there);
* leaving home, the big cat rolls down into the bottom-left corner (the pet's roll/), going
  home it rolls back into the big cat (mirrored if the corner cat faces left; the last
  frames unmirrored so it lands like the home picture);
* between other pages it hops (the pet's hop/), mirrored when going to the previous page;
* the animations are the chosen pet's (cat or dog, see assets.PETS).

Positions are native px relative to the activity content; Toga's logical px are converted
with the widgets' scale_in. Moving and scaling a view (setX / setScaleX) needs no layout
pass, so the animation stays smooth.
"""

import asyncio
import math

from . import assets
from .pet_overlay import _flip_box, load_pet_frames
from .widgets import DesktopPet


def supported(app):
    return app.main_window._impl.__class__.__module__.startswith("toga_android")


def _load(path):
    from android.graphics import BitmapFactory

    return BitmapFactory.decodeFile(str(path))


def _mirrored(bitmap):
    from android.graphics import Bitmap, Matrix

    m = Matrix()
    m.preScale(-1.0, 1.0)
    return Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), m, True)


class AndroidPetOverlay:
    RUN_TIME = DesktopPet.RUN_TIME  # one hop; the app sets it (app.RUN_TIME)
    SIZE = 120  # logical px, same box as on Windows
    UNMIRROR_AT = 4
    TRANSFORM_FRAME = 0.075  # s per roll frame
    MAX_STEP = 1 / 30  # s: a slow frame advances the animation at most this much

    def __init__(self, app, t):
        self.app, self.t = app, t
        self.anchor = None  # the nav bar's toga Canvas
        self.pet_view = None
        self.facing, self.frame = "right", 0
        self.run_start, self.task = 0.0, None
        self.transform_task, self.transforming = None, False
        self.shown = False
        self.views = None  # (root, shadow, cat, roll) once start() has run
        self.loaded = {}  # pet name -> (hop frames, roll frames, roll info)
        self.pet_name = None
        self.set_pet(app.store.settings["pet"])
        self._layout_listener = None

    # ---------------------------------------------------------------- setup

    def set_pet(self, pet_name):
        """Use this pet's animations (the one chosen in the settings)."""
        pet_name = assets.pet_key(pet_name)
        if pet_name == self.pet_name:
            return
        if pet_name not in self.loaded:
            self.loaded[pet_name] = load_pet_frames(pet_name, self._load, self._mirror)
        self.pet_name = pet_name
        self.frames, self.roll, self.info = self.loaded[pet_name]
        self.frame = 0
        if not self.transforming:
            self._place_rest()

    # ---- the native calls the shared logic below needs (macos.MacPetOverlay has its own)

    _load = staticmethod(_load)
    _mirror = staticmethod(_mirrored)

    @staticmethod
    def _show(view, shown):
        from android.view import View

        view.setVisibility(View.VISIBLE if shown else View.INVISIBLE)

    @staticmethod
    def _set_image(view, img):
        view.setImageBitmap(img)

    @staticmethod
    def _image_size(img):
        return img.getWidth(), img.getHeight()

    def _scale(self, value):
        return self.anchor._impl.scale_in(value) if self.anchor is not None else value

    def set_theme(self, t):
        self.t = t
        if self.views is not None:
            self._shadow_color()

    def _shadow_color(self):
        from android.graphics import Color
        from android.graphics.drawable import GradientDrawable

        oval = GradientDrawable()
        oval.setShape(GradientDrawable.OVAL)
        oval.setColor(Color.parseColor(self.t["line"]))
        self.views[1].setBackground(oval)

    def attach(self, anchor_canvas, pet_view):
        self.anchor, self.pet_view = anchor_canvas, pet_view
        self.set_pet(pet_view.pet_name)
        self._watch_layout()
        self._place_rest()

    def start(self, shown):
        """Add the views over Toga's content (after the main window is shown).

        A problem here must never stop the app from starting: the cat is just left out.
        """
        try:
            self._start(shown)
        except Exception:
            import traceback

            traceback.print_exc()
            self.views = None

    def _start(self, shown):
        import toga
        from android import R  # a Java class, not a package: R.id.content, not `from android.R`
        from android.view import View
        from android.widget import FrameLayout, ImageView

        activity = toga.App.app._impl.native
        root = activity.findViewById(R.id.content)

        def make(view, w=320, h=320):
            # Sized once here; afterwards only moved / scaled / shown / hidden, none of
            # which makes Android lay the screen out again (Toga treats every layout pass
            # as a resize, and that used to cancel the page slide).
            view.setClickable(False)
            view.setFocusable(False)
            view.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO)
            root.addView(view, FrameLayout.LayoutParams(w, h))
            view.setPivotX(0.0)
            view.setPivotY(0.0)
            return view

        shadow = make(View(activity), 100, 12)
        cat = make(ImageView(activity))
        roll = make(ImageView(activity))
        for view in (cat, roll):
            view.setScaleType(ImageView.ScaleType.FIT_XY)
        roll.setVisibility(View.INVISIBLE)
        self.views = (root, shadow, cat, roll)
        self._shadow_color()
        self._watch_layout()
        self._place_rest()
        self.set_shown(shown)

    def _watch_layout(self):
        """Re-place the cat whenever the nav bar moves (rotation, keyboard, resize)."""
        if self.anchor is None or self.views is None:
            return
        from android.view import View
        from java import dynamic_proxy

        overlay = self

        class OnLayout(dynamic_proxy(View.OnLayoutChangeListener)):
            def onLayoutChange(self, view, *args):
                try:  # an exception escaping into Java would crash the app
                    if not overlay.transforming:
                        overlay._place_rest()
                except Exception:
                    import traceback

                    traceback.print_exc()

        native = self.anchor._impl.native
        if getattr(self, "_watched", None) is not native:
            self._layout_listener = OnLayout()  # keep a reference: Java holds it weakly
            native.addOnLayoutChangeListener(self._layout_listener)
            self._watched = native

    # ---------------------------------------------------------------- geometry (px)

    def _origin(self, native):
        """Top-left of a native view, relative to the activity content."""
        from java import jarray, jint

        # a real Java int[]: Java writes the result into it (a Python list is only copied)
        here, root_at = jarray(jint)([0, 0]), jarray(jint)([0, 0])
        native.getLocationInWindow(here)
        self.views[0].getLocationInWindow(root_at)
        return here[0] - root_at[0], here[1] - root_at[1]

    def _rest_box(self):
        ax, ay = self._origin(self.anchor._impl.native)
        w, h = self._scale(self.SIZE * 1.25), self._scale(self.SIZE)
        return ax, ay - h + self._scale(4), w, h

    def _image_rect(self, img, box=None):
        """Where a hop frame is drawn inside the rest box (as on Windows)."""
        x, y, w, h = box or self._rest_box()
        ih = h - self._scale(8)
        img_w, img_h = self._image_size(img)
        iw = min(w, ih * img_w / img_h)
        ih = iw * img_h / img_w
        return x + (w - iw) / 2, y + h - self._scale(6) - ih, iw, ih

    @staticmethod
    def _put(view, rect):
        """Show `view` covering rect (x, y, w, h) — by moving and scaling, no layout."""
        x, y, w, h = rect
        params = view.getLayoutParams()
        view.setX(float(x))
        view.setY(float(y))
        view.setScaleX(float(w / params.width))
        view.setScaleY(float(h / params.height))

    def _place_rest(self):
        if self.views is None or self.anchor is None:
            return
        frames = self.frames[self.facing]
        if not frames:
            return
        img = frames[self.frame % len(frames)]
        box = self._rest_box()
        x, y, w, h = self._image_rect(img, box)
        self._set_image(self.views[2], img)
        self._put(self.views[2], (x, y, w, h))
        sw, sh = w * 0.6, self._scale(7)
        self._put(self.views[1], (box[0] + (box[2] - sw) / 2,
                                  box[1] + box[3] - self._scale(5) - sh / 2, sw, sh))

    def set_shown(self, shown):
        self.shown = shown
        if self.views is None:
            return
        self._show(self.views[1], shown)
        self._show(self.views[2], shown)

    # ---------------------------------------------------------------- page changes

    def can_transform(self):
        return (self.roll["right"] and self.views is not None and self.pet_view is not None
                and assets.pet_key(self.pet_view.pet_name) == self.pet_name
                and self.pet_view.pet_visible)

    def page_changed(self, old_home, new_home, step, shift_px=0):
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
        self.transform_task = asyncio.ensure_future(self._transform(old_home, shift_px))

    def stop_transform(self):
        task, self.transform_task = self.transform_task, None
        if task is not None:
            task.cancel()
        self._end_transform()

    def _end_transform(self):
        if not self.transforming:
            return
        self.transforming = False
        self._show(self.views[3], False)
        self._place_rest()

    def _home_rect(self, shift_px):
        """The big cat itself (px), after the home page moves shift_px logical px."""
        pv = self.pet_view
        ox, oy = self._origin(pv.canvas._impl.native)
        x, y, w, h = pv.pet_visible
        if "home" in self.info and pv.pet_rect:
            px, py, pw, ph = pv.pet_rect
            l, t, r, b = self.info["home"]
            x, y, w, h = px + l * pw, py + t * ph, (r - l) * pw, (b - t) * ph
        s = self._scale
        return ox + s(x + shift_px), oy + s(y), s(w), s(h)

    def _corner_rect(self, facing):
        img = self.frames[facing][0]
        x0, y0, iw, ih = self._image_rect(img)
        l, t, r, b = _flip_box(self.info.get("rest", (0, 0, 1, 1)), facing)
        return x0 + l * iw, y0 + t * ih, (r - l) * iw, (b - t) * ih

    def _frame_rect(self, frame, cat_rect, facing):
        """Picture bounds that put roll frame `frame`'s cat exactly on cat_rect."""
        l, t, r, b = _flip_box(self.info["frames"][frame], facing)
        x, y, w, h = cat_rect
        fw, fh = w / (r - l), h / (b - t)
        return x - l * fw, y - t * fh, fw, fh

    async def _transform(self, out, shift_px):
        roll_view = self.views[3]
        facing = "right" if out else self.facing
        if out:
            self.facing, self.frame = "right", 0
        n = len(self.roll[facing])
        home, corner = self._home_rect(shift_px), self._corner_rect(facing)
        if out:
            a, b = self._frame_rect(0, home, facing), self._frame_rect(n - 1, corner, facing)
        else:
            a, b = self._frame_rect(n - 1, corner, facing), self._frame_rect(0, home, "right")
        self.transforming = True
        self.pet_view.set_pet_hidden(True)
        self._show(self.views[1], False)  # the sitting cat and its shadow
        self._show(self.views[2], False)
        self._set_image(roll_view, self.roll[facing][0 if out else n - 1])
        self._put(roll_view, a)
        self._show(roll_view, True)
        loop = asyncio.get_running_loop()
        total = n * self.TRANSFORM_FRAME
        elapsed, last, shown = 0.0, loop.time(), None
        try:
            while (k := elapsed / total) < 1:
                index = min(int(k * n), n - 1)
                index = index if out else n - 1 - index
                art = facing
                if not out and facing == "left":  # unmirror the last frames (see Windows)
                    art = "left" if index >= self.UNMIRROR_AT else "right"
                if (art, index) != shown:
                    self._set_image(roll_view, self.roll[art][index])
                    shown = (art, index)
                e = (1 - math.cos(math.pi * k)) / 2
                self._put(roll_view, [p + (q - p) * e for p, q in zip(a, b)])
                await asyncio.sleep(1 / 120)
                now = loop.time()
                elapsed += min(now - last, self.MAX_STEP)
                last = now
        finally:
            if self.transform_task in (None, asyncio.current_task()):
                self.transform_task = None
                self._end_transform()
                self.set_shown(out)  # in the corner after leaving home; gone back home
                self.pet_view.set_pet_hidden(False)

    # ---------------------------------------------------------------- hop

    def run(self, step):
        self.facing = assets.run_facing(step)  # original frames (see assets)
        count = len(self.frames[self.facing])
        if not count:
            return
        self.run_start = asyncio.get_event_loop().time()
        if self.task is None:
            self.task = asyncio.ensure_future(self._run(count))
        else:
            self._place_rest()

    async def _run(self, count):
        loop = asyncio.get_running_loop()
        try:
            while (k := (loop.time() - self.run_start) / self.RUN_TIME) < 1:
                frame = (min(int(k * count), count - 1) + 1) % count  # 1, 2, ... then 0
                if frame != self.frame:
                    self.frame = frame
                    if not self.transforming:
                        self._place_rest()
                await asyncio.sleep(1 / 120)
        finally:
            self.task = None
            # sit in the original pose: the tail always on the same side, however it ran
            self.frame, self.facing = 0, assets.SIT_FACING
            if not self.transforming and self.views is not None:
                self._place_rest()
