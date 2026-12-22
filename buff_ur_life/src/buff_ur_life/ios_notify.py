"""iPhone / iPad: the daily reminder as real notifications (used through notify.py).

iOS keeps a list of notifications to show at given times, whether or not the app is open.
So every day of the coming weeks gets its own: the next days with their tasks, the days
after that (nobody opened the app for that long) with a general text. The list is written
again whenever the tasks or the settings change.
"""

import asyncio
import ctypes
from datetime import date, datetime, timedelta

GENERAL_DAYS = 30  # days with the general text, after those with their own (iOS keeps 64)
GENERAL_TEXT = "打開輕日常看看今天的任務吧 🐾"
PREFIX = "reminder-"  # + the date: each notification's id

_kept = {}  # Objective-C objects iOS doesn't keep alive for us
_last = {"title": "輕日常", "bodies": {}}


def _center():
    """The notification centre, set up to show reminders while the app is open, too."""
    from rubicon.objc import NSObject, ObjCBlock, ObjCClass, objc_block, objc_method
    from rubicon.objc.runtime import load_library

    if "center" not in _kept:
        load_library("UserNotifications")

        class BuffNotificationDelegate(NSObject):
            @objc_method
            def userNotificationCenter_willPresentNotification_withCompletionHandler_(
                    self, center, notification, handler: objc_block) -> None:
                # UNNotificationPresentationOptionSound | List | Banner
                ObjCBlock(handler, None, ctypes.c_ulong)(2 | 8 | 16)

        _kept["delegate"] = BuffNotificationDelegate.alloc().init()
        _kept["center"] = ObjCClass("UNUserNotificationCenter").currentNotificationCenter()
        _kept["center"].delegate = _kept["delegate"]
    return _kept["center"]


async def allowed():
    """May we notify? iOS asks the user the first time; afterwards it's their choice.

    Whoever wants to know while the question is on the screen waits for the same answer
    (a second request to iOS meanwhile was left hanging)."""
    if _kept.get("asking") is None:
        _kept["asking"] = asyncio.ensure_future(_ask())
        _kept["asking"].add_done_callback(lambda task: _kept.update(asking=None))
    return await asyncio.shield(_kept["asking"])


async def _ask():
    from rubicon.objc import Block, objc_id

    loop = asyncio.get_running_loop()
    answer = loop.create_future()

    def answered(granted: ctypes.c_bool, error: objc_id) -> None:  # (on another thread)
        loop.call_soon_threadsafe(
            lambda: None if answer.done() else answer.set_result(bool(granted)))

    block = Block(answered)  # (alive until the answer is here)
    _center().requestAuthorizationWithOptions(2 | 4, completionHandler=block)  # Sound | Alert
    result = await answer
    del block
    return result


def _add(name, title, body, when=None):
    """Hand one notification to iOS: at `when`, or now."""
    from rubicon.objc import ObjCClass

    content = ObjCClass("UNMutableNotificationContent").alloc().init()
    content.title, content.body = title, body
    content.sound = ObjCClass("UNNotificationSound").defaultSound
    trigger = None
    if when is not None:
        parts = ObjCClass("NSDateComponents").alloc().init()
        parts.year, parts.month, parts.day = when.year, when.month, when.day
        parts.hour, parts.minute = when.hour, when.minute
        trigger = ObjCClass("UNCalendarNotificationTrigger").triggerWithDateMatchingComponents(
            parts, repeats=False)
    _center().addNotificationRequest(
        ObjCClass("UNNotificationRequest").requestWithIdentifier(
            name, content=content, trigger=trigger),
        withCompletionHandler=None)


def update(settings, bodies, title):
    """Write the list again: bodies = {date: text} for the coming days."""
    _last.update(title=title, bodies=dict(bodies))
    _kept["update"] = asyncio.ensure_future(_update(dict(settings), dict(bodies), title))


async def _update(settings, bodies, title):
    center = _center()
    if not settings["remind_on"]:
        center.removeAllPendingNotificationRequests()
        return
    if not await allowed():
        return
    if _kept.get("update") is not asyncio.current_task():
        return  # something changed meanwhile: the newer update writes the list
    center.removeAllPendingNotificationRequests()
    hour, minute = (int(x) for x in settings["remind_time"].split(":"))
    last = max(bodies, default=date.today())
    days = {**bodies, **{last + timedelta(days=i + 1): GENERAL_TEXT for i in range(GENERAL_DAYS)}}
    for day, text in days.items():
        when = datetime(day.year, day.month, day.day, hour, minute)
        if when > datetime.now():
            _add(PREFIX + day.isoformat(), title, text, when)


def test():
    """Show today's reminder right now (settings page button)."""
    # (a new id each time: one that is still in the list would only be updated, quietly)
    _add(f"test-{datetime.now():%H%M%S}", _last["title"], _last["bodies"].get(date.today(), GENERAL_TEXT))
