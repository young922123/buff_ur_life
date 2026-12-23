"""Android home-screen widgets: 今日任務 (tap a task to check it off) and 行程.

The widgets are Java (android/java/com/buff_ur_life/*Widget*.java), since Python only runs
while the app does. This module hands them what to show for the coming days through
SharedPreferences ("buff_widgets"), and takes back the tasks checked off on the widget.

Everything here is a no-op off Android.
"""

import json
from datetime import timedelta

from . import theme as themes
from .scheduler import fmt_day, items_on

DAYS_AHEAD = 14  # so the widgets stay right for two weeks without opening the app


def _android():
    try:
        import toga
        from com.buff_ur_life import WidgetData  # noqa: F401 (built into the app)

        return toga.App.app._impl.native.getApplicationContext()
    except Exception:  # not Android, or an APK built without the widgets
        return None


def supported():
    return _android() is not None


def _argb(color):
    """'#RRGGBB' -> the signed int Android uses for the opaque colour."""
    return (0xFF000000 | int(color[1:], 16)) - (1 << 32)


def widget_data(tasks, today, t):
    """What the widgets show: tasks and events of the coming days, and theme `t`'s colours."""
    data = {"tasks": [], "events": [],
            "colors": {k: t[k] for k in ("bg", "card", "title", "sub", "accent")}}
    for i in range(DAYS_AHEAD):
        day = today + timedelta(days=i)
        for x in items_on(tasks, day):
            item = {"id": x.id, "title": x.title, "day": day.isoformat(), "time": x.time or "",
                    "dot": _argb(themes.dot(t, x))}
            if x.kind == "fixed":
                item.update(label=fmt_day(day), sub=x.time or "整天")
                data["events"].append(item)
            else:
                sub = f"{x.minutes} 分鐘"
                item.update(done=x.done, sub=f"{x.time} · {sub}" if x.time else sub)
                data["tasks"].append(item)
    return data


def _prefs(context):
    from com.buff_ur_life import WidgetData

    return context.getSharedPreferences(WidgetData.PREFS, 0)  # 0 = MODE_PRIVATE


def update(tasks, today, t):
    """Give the widgets the current tasks and redraw them."""
    context = _android()
    if context is None:
        return
    from com.buff_ur_life import WidgetData

    data = json.dumps(widget_data(tasks, today, t), ensure_ascii=False)
    _prefs(context).edit().putString("data", data).commit()
    WidgetData.refresh(context)


def take_toggles():
    """{task id: done} checked off / un-checked on the widget since last asked."""
    context = _android()
    if context is None:
        return {}
    prefs = _prefs(context)
    toggles = json.loads(prefs.getString("toggles", "{}"))
    if toggles:
        prefs.edit().remove("toggles").commit()
    return toggles
