"""macOS: what the app needs beyond Toga to look and feel as it does elsewhere.

* the floating pet (roll / hop), as image views on top of the window's content;
* paging: the pages follow the mouse or a two-finger swipe and always settle on a page;
* thin scroll bars that take no room, and none under the pages;
* native controls that match the app's theme rather than the system's dark mode;
* a window that can be made narrower again; dictation for the 語音輸入 button.

Every function is a no-op (or False) on other platforms.
"""

import time

from .android_pet import AndroidPetOverlay


def supported(app):
    return type(app.main_window._impl).__module__.startswith("toga_cocoa")


def _is_cocoa(widget):
    return type(widget._impl).__module__.startswith("toga_cocoa")


# ------------------------------------------------------------------ window

def match_appearance(window, dark):
    """Native controls (text boxes, menus, switches) in the theme's light / dark look.

    They followed the system: in dark mode they turned dark, or white on cream and so
    invisible, on the app's light pages."""
    if not _is_cocoa(window):
        return
    from rubicon.objc import ObjCClass

    name = "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua"
    window._impl.native.appearance = ObjCClass("NSAppearance").appearanceNamed(name)


def let_window_shrink(window, min_width):
    """Toga makes the content's width the window's minimum; the app's column has a fixed
    width (it follows the window afterwards), so the window could never get narrower."""
    impl = window._impl
    if getattr(impl.container, "_lets_shrink", False):
        return

    def on_refresh(container):
        layout = impl.interface.content.layout
        width, height = min(layout.min_width, min_width), layout.min_height
        frame = impl.native.frame.size
        if frame.width < width or frame.height < height:
            impl.set_size((max(frame.width, width), max(frame.height, height)))
        container.min_width, container.min_height = width, height

    impl.container.on_refresh = on_refresh
    impl.container._lets_shrink = True


def slim_scroll_bars(app):
    """Scroll bars that float over the page and fade out, in this app only. With a mouse
    attached macOS shows wide permanent ones, which take their width from the page.
    Someone who chose "always show scroll bars" in System Settings keeps them.

    Call before any scroll view exists. (Setting scrollerStyle on each view doesn't last:
    joining a window puts the preferred style back.)"""
    if not supported(app):
        return
    from rubicon.objc import ObjCClass

    key, domain = "AppleShowScrollBars", "NSArgumentDomain"  # (in memory, never saved)
    defaults = ObjCClass("NSUserDefaults").standardUserDefaults
    if str(defaults.stringForKey(key)) != "Always":
        values = dict(defaults.volatileDomainForName(domain) or {})
        values[key] = "WhenScrolling"
        defaults.setVolatileDomain(values, forName=domain)


def start_dictation():
    """Start macOS dictation in the focused text box; False if it isn't available."""
    from rubicon.objc import SEL, ObjCClass

    app = ObjCClass("NSApplication").sharedApplication
    return bool(app.sendAction(SEL("startDictation:"), to=None, **{"from": None}))


# ------------------------------------------------------------------ paging

class WheelPager:
    """Two-finger swipes (and sideways mouse wheels) turn the pages like a phone's home
    screen: the pages follow the fingers and settle on one page when they lift. Left to
    itself the scroll view coasts across pages and can stop between two."""

    BEGAN, ENDED, CANCELLED = 1, 8, 16  # NSEventPhase
    WHEEL_PAUSE = 0.35  # s between page turns for a wheel without phases

    def __init__(self, app):
        self.app = app
        self.sideways = False  # is the current (or last) gesture ours?
        self.moved, self.samples, self.turned = 0.0, [], 0.0

    def busy_elsewhere(self):
        """Something other than the pages is showing (settings, login, tutorial...)."""
        return self.app.main_window.content is not self.app.root_box

    def wheel(self, dx, dy, phase, momentum):
        """One scroll event; True if it was for the pages (nothing else should get it)."""
        if self.busy_elsewhere():
            return False
        now = time.monotonic()
        if momentum:  # coasting after the fingers lifted: the pages have settled already
            return self.sideways
        if not phase:  # a plain mouse wheel, tilted or with shift
            if abs(dx) <= abs(dy):
                return False
            if now - self.turned > self.WHEEL_PAUSE:
                self.turned = now
                self.app.swipe_page(-1 if dx > 0 else 1)
            return True
        if phase & self.BEGAN:
            self.sideways = abs(dx) > abs(dy)
            self.moved, self.samples = 0.0, [(now, 0.0)]
            if self.sideways:
                self.app.begin_page_drag()
        if not self.sideways:
            return False
        if phase & (self.ENDED | self.CANCELLED):
            t0, x0 = self.samples[0]
            t1, x1 = self.samples[-1]
            still = now - t1 > 0.12  # the fingers rested before lifting: no flick
            velocity = 0.0 if still or t1 - t0 < 0.005 else (x1 - x0) / (t1 - t0)
            self.app.settle_pages(velocity, self.app.drag_start_page)
            return True
        self.moved += dx
        self.samples = (self.samples + [(now, self.moved)])[-8:]
        self.app.drag_pages(self.moved)
        return True


def install_paging(app, dragger):
    """Page with the mouse and the trackpad; returns move(offset) for the page track."""
    from ctypes import c_void_p

    from rubicon.objc import Block, NSPoint, ObjCClass, ObjCInstance, objc_id

    from .widgets import Drawn

    impl = app.pager._impl
    native = impl.native
    # No scroll bar under the pages. Toga reads "can it scroll sideways?" from that bar,
    # and lays the track out by the answer, so the answer has to stay yes.
    impl.get_horizontal = lambda: True
    native.hasHorizontalScroller = False
    native.horizontalScrollElasticity = 1  # NSScrollElasticityNone

    event_class = ObjCClass("NSEvent")
    Drawn.page_dragger = dragger(app, lambda: event_class.mouseLocation.x)

    if getattr(app, "wheel_pager", None) is None:  # once: it outlives theme rebuilds
        app.wheel_pager = WheelPager(app)

        def on_scroll(event_id) -> c_void_p:
            try:
                event = ObjCInstance(event_id)
                if (event.windowNumber == app.main_window._impl.native.windowNumber
                        and app.wheel_pager.wheel(event.scrollingDeltaX, event.scrollingDeltaY,
                                                  int(event.phase), int(event.momentumPhase))):
                    return None  # ours: nobody else gets it
            except Exception:  # never let scrolling break
                import traceback

                traceback.print_exc()
            return event_id.value  # (a plain address: ctypes can't hand an objc_id back)

        scroll_wheel = 1 << 22  # NSEventMaskScrollWheel
        app._wheel_block = Block(on_scroll, c_void_p, objc_id)
        app._wheel_monitor = event_class.addLocalMonitorForEventsMatchingMask(
            scroll_wheel, handler=app._wheel_block)

    def move(offset):
        # (not Toga's horizontal_position: that stops at the ends, a drag springs past them)
        native.contentView.scrollToPoint(NSPoint(offset, 0))
        native.reflectScrolledClipView(native.contentView)

    return move


# ------------------------------------------------------------------ the floating pet

_classes = {}


def _view_classes():
    """Image and oval views the mouse goes straight through."""
    if not _classes:
        from rubicon.objc import NSPoint, NSRect, ObjCClass, objc_id, objc_method

        class BuffPetImage(ObjCClass("NSImageView")):
            @objc_method
            def hitTest_(self, point: NSPoint) -> objc_id:
                return None

        class BuffPetShadow(ObjCClass("NSBox")):
            @objc_method
            def hitTest_(self, point: NSPoint) -> objc_id:
                return None

            @objc_method
            def drawRect_(self, rect: NSRect) -> None:
                self.fillColor.setFill()
                ObjCClass("NSBezierPath").bezierPathWithOvalInRect(self.bounds).fill()

        _classes.update(image=BuffPetImage, shadow=BuffPetShadow)
    return _classes


class MacPetOverlay(AndroidPetOverlay):
    """The Android floating pet, with macOS views: same places, same animations."""

    @staticmethod
    def _load(path):
        from rubicon.objc import ObjCClass

        return ObjCClass("NSImage").alloc().initWithContentsOfFile(str(path))

    @staticmethod
    def _mirror(img):
        from rubicon.objc import NSRect, ObjCClass

        size = img.size
        out = ObjCClass("NSImage").alloc().initWithSize(size)
        out.lockFocus()
        flip = ObjCClass("NSAffineTransform").transform()
        flip.translateXBy(size.width, yBy=0)
        flip.scaleXBy(-1.0, yBy=1.0)
        flip.concat()
        img.drawInRect(NSRect((0, 0), (size.width, size.height)))
        out.unlockFocus()
        return out

    @staticmethod
    def _show(view, shown):
        view.setHidden(not shown)

    @staticmethod
    def _set_image(view, img):
        view.image = img

    @staticmethod
    def _image_size(img):
        return img.size.width, img.size.height

    @staticmethod
    def _put(view, rect):
        from rubicon.objc import NSRect

        x, y, w, h = rect
        view.frame = NSRect((x, y), (w, h))

    def _scale(self, value):
        return value  # macOS / iOS lay out in logical px, whatever the screen

    def _shadow_color(self):
        from toga.colors import Color
        from toga_cocoa.colors import native_color

        self.views[1].fillColor = native_color(Color.parse(self.t["line"]))
        self.views[1].needsDisplay = True

    def _make_views(self):
        root = self.app.main_window._impl.container.native
        classes = _view_classes()
        shadow, cat, roll = (classes[k].alloc().init() for k in ("shadow", "image", "image"))
        for view in (cat, roll):
            view.imageScaling = 1  # NSImageScaleAxesIndependently: fill the frame
        return root, shadow, cat, roll

    def _start(self, shown):
        self.views = self._make_views()
        self._raise()
        self._show(self.views[3], False)
        self._shadow_color()
        self._watch_layout()
        self._place_rest()
        self.set_shown(shown)

    def _raise(self):
        for view in self.views[1:]:
            self.views[0].addSubview(view)  # (again: moves it to the front)

    def attach(self, anchor_canvas, pet_view):
        super().attach(anchor_canvas, pet_view)
        if self.views is not None:
            self._raise()  # the window's new content was added above the pet

    def _watch_layout(self):
        pass  # app.fit_pages places the pet again after every resize

    def replace(self):
        if not self.transforming:
            self._place_rest()

    def _origin(self, native):
        rect = native.convertRect(native.bounds, toView=self.views[0])
        return rect.origin.x, rect.origin.y
