"""Do many widget changes with one layout pass instead of one per change.

Toga lays out the whole tree (every widget's position and size) after *each* change
that can affect it: a label's text, a style property, adding or removing a child. When
the app changes many things at once (re-wrapping all labels after a resize, rebuilding
lists, re-fitting five pages), that meant dozens of full layouts in a row, and the
window froze for seconds.
"""

import contextlib

import toga

_batch = {"roots": None}  # while batching: the layout roots waiting for their one pass


@contextlib.contextmanager
def batch_layout():
    """Inside this block, widgets still update at once but layout passes are collected;
    each affected layout root is laid out once when the block ends.

    Roots are laid out in the order they were first touched. Use it for changes inside
    sibling roots (e.g. the pages), not to batch a scroll area together with what's in it.
    """
    if _batch["roots"] is not None:  # already batching: the outer block does the layout
        yield
        return
    touched = _batch["roots"] = {}  # id -> widget whose layout changed (insertion order)
    original = toga.Widget.refresh

    def deferred(widget):
        widget._impl.refresh()  # the widget's own size hint: cheap, keep it current
        touched.setdefault(id(widget), widget)

    toga.Widget.refresh = deferred
    try:
        yield
    finally:
        toga.Widget.refresh = original
        _batch["roots"] = None
        # Resolve roots only now: a widget changed before it was added to a page has
        # that page as its root by the end, so the page is laid out once, not per widget.
        roots = {}
        for widget in touched.values():
            root = widget._root or widget
            if root._impl.container is not None:  # detached widgets have nothing to lay out
                roots.setdefault(id(root), root)
        for root in roots.values():
            try:
                root.refresh()
            except Exception:  # a root removed while batching: nothing to lay out
                pass


def set_widths_with_one_layout(widgets, width):
    """Set style.width on several widgets of one layout tree with a single layout pass.

    Each assignment would lay out the whole tree again; so all but the last are set with
    Toga's style applicator detached (no layout), and the last one lays out everything.
    """
    widgets = list(widgets)
    for widget in widgets[:-1]:
        style = widget.style
        # (the raw attribute: assigning style._applicator re-applies every property,
        # which is a full layout again)
        applicator = getattr(style, "_assigned_applicator", None)
        try:
            style._assigned_applicator = None
            style.width = width
        finally:
            style._assigned_applicator = applicator
    if widgets:
        last = widgets[-1]
        if last.style.width == width:  # unchanged: assigning wouldn't trigger the layout
            last.refresh()
        else:
            last.style.width = width


def batched(method):
    """Decorator: run the method inside batch_layout() (one layout per page it changes)."""
    import functools

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        with batch_layout():
            return method(*args, **kwargs)
    return wrapper
