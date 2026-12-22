"""Phone notifications for the daily reminder.

iOS: see ios_notify.py. Android:

The notification itself is posted by android/java/com/buff_ur_life/ReminderReceiver.java,
woken by an alarm at the reminder time, so it comes even when the app is closed. This
module hands it what it needs through SharedPreferences ("buff_reminder"): on/off, the
time, the title, and the text for each of the next days (today's items, written by the
app whenever the tasks change), then asks it to (re)schedule the alarm.

Everything here is a no-op on computers (desktop keeps the in-app reminder dialog).
"""

import sys
from datetime import date, timedelta

DAYS_AHEAD = 14  # reminder texts written in advance (refreshed whenever tasks change)
IOS = sys.platform == "ios"
PERMISSION = "android.permission.POST_NOTIFICATIONS"


def _android():
    try:
        import toga
        from com.buff_ur_life import ReminderReceiver  # noqa: F401 (built into the app)

        return toga.App.app._impl.native  # the activity
    except Exception:  # not Android, or an APK built without the receiver
        return None


def supported():
    return IOS or _android() is not None


def update(settings, bodies, title):
    """Store the reminder settings / texts and set the next alarm (or cancel it).

    bodies: {date: text} for the coming days.
    """
    if IOS:
        from . import ios_notify

        ios_notify.update(settings, bodies, title)
        return
    activity = _android()
    if activity is None:
        return
    from android.content import Context
    from com.buff_ur_life import ReminderReceiver

    context = activity.getApplicationContext()
    hour, minute = (int(x) for x in settings["remind_time"].split(":"))
    edit = context.getSharedPreferences(ReminderReceiver.PREFS, Context.MODE_PRIVATE).edit()
    edit.clear()  # drop the texts of days that have passed
    edit.putBoolean("enabled", bool(settings["remind_on"]))
    edit.putInt("hour", hour)
    edit.putInt("minute", minute)
    edit.putString("title", title)
    edit.putString("body_default", "打開輕日常看看今天的任務吧 🐾")
    for day, text in bodies.items():
        edit.putString(f"body_{day.isoformat()}", text)
    edit.commit()
    ReminderReceiver.schedule(context)


async def allowed():
    """iOS: may we notify? (Asks the user if they haven't been asked yet.)"""
    from . import ios_notify

    return await ios_notify.allowed()


def has_permission():
    activity = _android()
    if activity is None:
        return False
    from android.content.pm import PackageManager
    from android.os import Build

    if Build.VERSION.SDK_INT < 33:  # before Android 13 no permission is needed
        return True
    return activity.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED


def ask_permission():
    """Android 13+: show the system "allow notifications?" prompt (if not allowed yet)."""
    activity = _android()
    if activity is None or has_permission():
        return
    from java import jarray
    from java.lang import String

    activity.requestPermissions(jarray(String)([PERMISSION]), 4201)


def test():
    """Post the reminder right now (settings page button)."""
    if IOS:
        from . import ios_notify

        ios_notify.test()
        return
    activity = _android()
    if activity is None:
        return
    from com.buff_ur_life import ReminderReceiver

    ReminderReceiver.show(activity.getApplicationContext())


def upcoming_days(today=None):
    today = today or date.today()
    return [today + timedelta(days=i) for i in range(DAYS_AHEAD)]
