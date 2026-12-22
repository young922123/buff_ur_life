"""iPhone / iPad: what the app needs beyond Toga to look and feel as it does on Android.

* the floating pet (roll / hop), as image views on top of the window's content;
* paging: the pages follow the finger and always settle on a page;
* scroll areas without bars, that start at the top and make room for the keyboard;
* the title bar and native controls in the app's theme;
* choosing a picture from the photo library (大頭貼).

Only call these when supported(app) says so, unless noted.
"""

import asyncio
import ctypes

from .macos import MacPetOverlay


def supported(app):
    return type(app.main_window._impl).__module__.startswith("toga_iOS")


def _is_ios(widget):
    return type(widget._impl).__module__.startswith("toga_iOS")


def _get(value):
    """A UIKit getter's value: rubicon gives some as properties and some as methods."""
    return value() if callable(value) else value


# ------------------------------------------------------------------ window

def match_theme(window, dark, background):
    """Title bar and native controls in the theme's colours, not the phone's dark mode.
    (No-op on other platforms.)"""
    if not _is_ios(window):
        return
    from toga.colors import Color
    from toga_iOS.colors import native_color

    native = window._impl.native
    native.overrideUserInterfaceStyle = 2 if dark else 1  # UIUserInterfaceStyleDark / Light
    native.backgroundColor = native_color(Color.parse(background))
    # the clock and battery icons: again a moment later, as at launch it is too early
    # (they stayed white on the light page when the phone was in dark mode)
    bar = native.rootViewController.setNeedsStatusBarAppearanceUpdate
    bar()
    asyncio.get_event_loop().call_later(0.5, bar)


def hide_keyboard(app):
    app.main_window._impl.native.endEditing(True)


# ------------------------------------------------------------------ scrolling

def tune_scroll(scroll):
    """No bars; no automatic insets (they left screens scrolled down by the title bar's
    height when swapped in); dragging puts the keyboard away. (No-op elsewhere.)"""
    if not _is_ios(scroll):
        return
    native = scroll._impl.native
    native.showsVerticalScrollIndicator = False
    native.showsHorizontalScrollIndicator = False
    native.contentInsetAdjustmentBehavior = 2  # ...Never
    native.keyboardDismissMode = 1  # ...OnDrag

    # A screen swapped into the window has no size until UIKit's next layout pass, but
    # Toga may lay its content out before that: at width 0, so everything came out blank.
    impl = scroll._impl
    set_bounds, laid_out = impl.set_bounds, [None]

    def settle():
        window = _get(native.window)
        if window is None:
            return
        window.layoutIfNeeded()
        size = native.frame.size.width, native.frame.size.height
        if size != laid_out[0] and scroll.content is not None:
            laid_out[0] = size
            scroll.content.refresh()

    def set_bounds_and_settle(*bounds):
        set_bounds(*bounds)
        asyncio.get_event_loop().call_soon(settle)

    impl.set_bounds = set_bounds_and_settle


def show_whole_placeholder(text_input, width):
    """Toga shows only the first line of a long hint in a multi-line box."""
    if _is_ios(text_input):
        label = text_input._impl.placeholder_label
        label.numberOfLines = 0
        label.preferredMaxLayoutWidth = width


def fit_inputs(t, switch, text, *inputs):
    """The task editor: a shorter text for a switch (iOS keeps it on one line, and the long
    one pushed the switch off the screen), and menus / number boxes in the theme's input colours."""
    if not _is_ios(switch):
        return
    from toga.colors import Color
    from toga_iOS.colors import native_color

    switch.text = text
    for widget in inputs:
        widget._impl.native.backgroundColor = native_color(Color.parse(t["input_bg"]))
        widget._impl.native.textColor = native_color(Color.parse(t["input_text"]))


_classes = {}


def _pager_delegate_class():
    if "pager" not in _classes:
        from rubicon.objc import CGPoint, NSObject, objc_method, objc_property

        class BuffPagerDelegate(NSObject):
            app = objc_property(object, weak=True)

            @objc_method
            def scrollViewDidScroll_(self, scroll_view) -> None:
                self.app.pager.on_scroll()

            @objc_method
            def scrollViewWillBeginDragging_(self, scroll_view) -> None:
                self.app.finger_down = True
                self.app.begin_page_drag()  # (also stops a slide that is still running)

            @objc_method
            def scrollViewWillEndDragging_withVelocity_targetContentOffset_(
                    self, scroll_view, velocity: CGPoint, target: ctypes.c_void_p) -> None:
                # Stop iOS's own coasting where the finger let go (that is what could end
                # between two pages) and glide to a page ourselves, as everywhere else.
                here = scroll_view.contentOffset
                ctypes.cast(target, ctypes.POINTER(CGPoint))[0] = CGPoint(here.x, here.y)
                self.app.finger_down = False
                speed = -velocity.x * 1000  # pt/ms of the content -> px/s of the finger
                self.app.loop.call_soon(self.app.settle_pages, speed, self.app.drag_start_page)

        _classes["pager"] = BuffPagerDelegate
    return _classes["pager"]


def install_paging(app):
    """Page by swiping; returns move(offset) for the page track."""
    from rubicon.objc import NSPoint

    native = app.pager._impl.native
    app._pager_delegate = _pager_delegate_class().alloc().init()  # (UIKit holds it weakly)
    app._pager_delegate.app = app
    native.delegate = app._pager_delegate

    def move(offset):
        # (not Toga's horizontal_position: iOS animates that, on top of our own slide)
        native.setContentOffset(NSPoint(offset, 0), animated=False)

    return move


def watch_keyboard(app):
    """Leave room for the keyboard under the page, and keep the text box in view above it."""
    from rubicon.objc import CGRect, NSObject, ObjCClass, SEL, objc_method, objc_property

    if getattr(app, "_keyboard_watcher", None) is not None:
        return

    from toga_iOS.libs import UIKeyboardFrameEndUserInfoKey, UIKeyboardWillChangeFrameNotification

    if "keyboard" not in _classes:
        class BuffKeyboardWatcher(NSObject):
            app = objc_property(object, weak=True)

            @objc_method
            def keyboardMoves_(self, notification) -> None:
                frame = _get(notification.userInfo).objectForKey(UIKeyboardFrameEndUserInfoKey)
                make_room(self.app, _get(frame.CGRectValue))

        _classes["keyboard"] = BuffKeyboardWatcher

    app._keyboard_watcher = _classes["keyboard"].alloc().init()
    app._keyboard_watcher.app = app
    ObjCClass("NSNotificationCenter").defaultCenter.addObserver(
        app._keyboard_watcher, selector=SEL("keyboardMoves:"),
        name=UIKeyboardWillChangeFrameNotification, object=None)


def make_room(app, keyboard):
    """keyboard: its frame in window coordinates (below the screen while hidden)."""
    from rubicon.objc import NSRect, ObjCClass

    window = app.main_window._impl.native
    old, app._keyboard_scroll = getattr(app, "_keyboard_scroll", None), None
    if old is not None:
        _set_bottom_inset(old, 0)
    _shift_screen(app, 0)
    box = next((b for b in _text_boxes(window) if _get(b.isFirstResponder)), None)
    if box is None:
        return
    # the scroll area the text box is in (whatever screen it is on)
    scroll, kind = _get(box.superview), ObjCClass("UIScrollView")
    while scroll is not None and not scroll.isKindOfClass(kind):
        scroll = _get(scroll.superview)
    if scroll is None:  # a screen that doesn't scroll (小卡片): move all of it up
        rect = box.convertRect(box.bounds, toView=window)
        _shift_screen(app, max(0, rect.origin.y + rect.size.height + 12 - keyboard.origin.y))
        return
    area = scroll.convertRect(scroll.bounds, toView=window)
    covered = area.origin.y + area.size.height - keyboard.origin.y
    if covered <= 0:
        return
    app._keyboard_scroll = scroll
    _set_bottom_inset(scroll, covered)
    rect = box.convertRect(box.bounds, toView=scroll)
    scroll.scrollRectToVisible(NSRect((rect.origin.x, rect.origin.y),
                                      (rect.size.width, rect.size.height + 12)), animated=True)


def _shift_screen(app, up):
    from rubicon.objc import NSRect

    root = app.main_window._impl.container.native
    size = root.bounds.size
    root.bounds = NSRect((0, up), (size.width, size.height))
    # (the title bar stays where it is: hide it rather than have it over the screen)
    app.main_window._impl.container.controller.navigationBar.alpha = 0.0 if up else 1.0


def _set_bottom_inset(scroll, bottom):
    inset = scroll.contentInset
    inset.bottom = bottom
    scroll.contentInset = inset


def _text_boxes(view):
    from rubicon.objc import ObjCClass

    kinds = ObjCClass("UITextField"), ObjCClass("UITextView")
    for child in _get(view.subviews):
        if any(child.isKindOfClass(kind) for kind in kinds):
            yield child
        else:
            yield from _text_boxes(child)


# ------------------------------------------------------------------ 大頭貼

def _picker_delegate_class():
    if "picker" not in _classes:
        from rubicon.objc import NSObject, objc_method, objc_property

        class BuffPictureDelegate(NSObject):
            done = objc_property(object)  # the future pick_picture waits for

            @objc_method
            def imagePickerController_didFinishPickingMediaWithInfo_(self, picker, info) -> None:
                picker.dismissViewControllerAnimated(True, completion=None)
                if not self.done.done():
                    self.done.set_result(
                        info.objectForKey("UIImagePickerControllerOriginalImage"))

            @objc_method
            def imagePickerControllerDidCancel_(self, picker) -> None:
                picker.dismissViewControllerAnimated(True, completion=None)
                if not self.done.done():
                    self.done.set_result(None)

        _classes["picker"] = BuffPictureDelegate
    return _classes["picker"]


async def pick_picture(app):
    """The system photo chooser (needs no permission): a UIImage, None if cancelled."""
    from rubicon.objc import ObjCClass

    delegate = _picker_delegate_class().alloc().init()
    delegate.done = asyncio.get_running_loop().create_future()
    picker = ObjCClass("UIImagePickerController").alloc().init()
    picker.delegate = delegate  # (held weakly: `delegate` stays alive while we wait)
    picker.modalPresentationStyle = 0  # full screen: it can't be swiped away unnoticed
    app.main_window._impl.native.rootViewController.presentViewController(
        picker, animated=True, completion=None)
    return await delegate.done


def round_icon(image, size):
    """A UIImage (or picture bytes) -> PNG bytes of its centre square, cut into a size x size circle."""
    from rubicon.objc import Block, NSRect, NSSize, ObjCClass, objc_id
    from toga_iOS.images import nsdata_to_bytes

    if isinstance(image, bytes):  # (a picture file: this device's saved icon)
        image = ObjCClass("UIImage").imageWithData(
            ObjCClass("NSData").dataWithBytes(image, length=len(image)))
        if image is None:
            raise ValueError("這個檔案不是圖片。")
    shape = ObjCClass("UIGraphicsImageRendererFormat").alloc().init()
    shape.scale = 1.0  # real pixels
    shape.opaque = False
    renderer = ObjCClass("UIGraphicsImageRenderer").alloc().initWithSize(
        NSSize(size, size), format=shape)
    w, h = image.size.width, image.size.height  # (as seen: phone photos come upright)
    zoom = size / min(w, h)
    w, h = w * zoom, h * zoom

    def draw(context):
        circle = ObjCClass("UIBezierPath").bezierPathWithOvalInRect(NSRect((0, 0), (size, size)))
        circle.addClip()
        ObjCClass("UIColor").whiteColor.setFill()  # under a see-through picture
        circle.fill()
        image.drawInRect(NSRect(((size - w) / 2, (size - h) / 2), (w, h)))

    return nsdata_to_bytes(renderer.PNGDataWithActions(Block(draw, None, objc_id)))


# ------------------------------------------------------------------ the floating pet

class IosPetOverlay(MacPetOverlay):
    """The same floating pet with UIKit's image views (they don't take touches)."""

    @staticmethod
    def _load(path):
        from rubicon.objc import ObjCClass

        return ObjCClass("UIImage").imageWithContentsOfFile(str(path))

    @staticmethod
    def _mirror(img):
        return img.imageWithHorizontallyFlippedOrientation()

    def _shadow_color(self):
        from rubicon.objc import Block, NSRect, NSSize, ObjCClass, objc_id
        from toga.colors import Color
        from toga_iOS.colors import native_color

        color = native_color(Color.parse(self.t["line"]))

        def draw(context):
            color.setFill()
            ObjCClass("UIBezierPath").bezierPathWithOvalInRect(
                NSRect((0, 0), (80, 8))).fill()

        self.views[1].image = ObjCClass("UIGraphicsImageRenderer").alloc().initWithSize(
            NSSize(80, 8)).imageWithActions(Block(draw, None, objc_id))

    def _make_views(self):
        from rubicon.objc import ObjCClass

        root = self.app.main_window._impl.container.native
        shadow, cat, roll = (ObjCClass("UIImageView").alloc().init() for _ in range(3))
        for view in (shadow, cat, roll):
            view.userInteractionEnabled = False
        return root, shadow, cat, roll
