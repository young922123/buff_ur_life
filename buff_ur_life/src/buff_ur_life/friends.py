"""好友頁：好友列表（留言）＋ 行事曆（和好友的行程疊在一起看）。

Two tabs (設計稿 15、19、20):

* 好友 — a bar for you (on top) and one per friend: picture, name, their 留言 (tap your
  own bar to write yours) and, display only, a milk bottle. ＋ adds a friend by their
  account name (帳號名稱).
* 行事曆 — you and your friends as circles on top: tap one to show / hide their
  schedule, each person in their own colour, by month or by week. 「尋找共同空檔」 lists
  times when nobody selected has anything.

The data lives in Supabase (social.py); network calls run in the background.
"""

import asyncio
import copy
import math
from datetime import date, datetime, timedelta

import toga
from toga.style.pack import COLUMN, ROW, Pack

from . import assets, avatar, social
from .batching import batched
from .calendar_view import MONTHS_CN, MonthView
from .scheduler import WEEKDAY_CN, items_on
from .settings_widgets import draw_in_circle, draw_landscape
from .widgets import ArrowHeader, Drawn, Pill, Segmented, draw_fitted, font

PERSON_COLORS = ["#A8B590", "#C58A6A", "#D99A9A", "#8FA9C4", "#B39DDB", "#E0B86B", "#7FB5A8"]
REFRESH_AFTER = 30  # s: entering the page re-loads friends if the data is older than this
FREE_MIN = 60  # minutes: the shortest common free time worth listing


def tint(color, amount=0.6):
    """`color` mixed with white (the light chip colours of the design)."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(c + (255 - c) * amount):02X}" for c in (r, g, b))


# ---------------------------------------------------------------- drawn pieces

def draw_milk(p, cx, cy, s):
    """A little milk bottle (the design's milk; display only for now)."""
    w, h = 22 * s, 40 * s
    x, y = cx - w / 2, cy - h / 2
    p.rect(x + 3 * s, y, w - 6 * s, 7 * s, "#9C8CC8", 2 * s)  # cap
    p.rect(x, y + 6 * s, w, h - 6 * s, "#FFFFFF", 5 * s)
    p.outline(x, y + 6 * s, w, h - 6 * s, "#BDB6D6", 5 * s, 1.2)
    p.rect(x + 1.5 * s, y + 15 * s, w - 3 * s, 10 * s, "#F6D5DA")
    p.text("MILK", cx, y + 20 * s, "#D2455A", font(max(5, round(5.5 * s)), True), center=True)


class FriendBar(Drawn):
    """One bar of the 好友列表: picture, name, 留言, milk."""

    HEIGHT = 84

    def __init__(self, t, name, message, milk=0, avatar=None, is_me=False, on_press=None,
                 on_milk=None):
        super().__init__(t, height=self.HEIGHT, on_press=on_press)
        self.name, self.message, self.milk = name, message, milk
        self.on_milk = on_milk  # friends' bars: the milk on the right sends them a milk
        self.avatar, self.is_me = avatar, is_me

    def paint(self, p, w, h):
        t = self.t
        fill = t["card"] if t.get("dark") else "#FFFFFF"
        p.rect(1, 2, w - 2, h - 4, fill, (h - 4) / 2)
        p.outline(1, 2, w - 2, h - 4, t["line"], (h - 4) / 2, 1)
        r, cx, cy = 27, 44, h / 2
        if self.avatar is not None:
            p.circle(cx, cy, r, "#FFFFFF")
            draw_in_circle(p, self.avatar, cx, cy, r, fill=1.0)
        else:
            draw_landscape(p, cx, cy, r)
        right = w - 24
        milk = assets.image("gifts/milk.png") if self.on_milk else None
        if milk is not None:  # (design: milk.png on the right of each friend's bar)
            draw_fitted(p, milk, w - 62, cy - 24, 32, 48)
            right = w - 76
        elif self.milk:
            draw_milk(p, w - 50, cy, 1.0)
            right = w - 76
        x0 = cx + r + 18
        nf, mf = font(14, bold=self.is_me), font(13)
        name = p.fit(self.name + ("（我）" if self.is_me else ""), right - x0, nf)
        message = self.message or ("點這裡留言給朋友看…" if self.is_me else "")
        color = t["sub"] if self.message else t["line"]
        x = x0 + p.width(name, nf) + 16
        if not message or right - x >= min(140, p.width(message, mf)):
            p.text(name, x0, cy, t["title"], nf)  # name and message on one line
            if message:
                p.text(p.fit(message, right - x, mf), x, cy, color, mf)
        else:  # too little room beside the name: the message goes underneath
            p.text(name, x0, cy - 11, t["title"], nf)
            p.text(p.fit(message, right - x0, mf), x0, cy + 13, color, mf)


def _friend_bar_press(self, x, y):
    w, _ = self.size
    if self.on_milk is not None and x >= w - 76:
        self.on_milk()
    elif self.on_press:
        self.on_press(self)


FriendBar.press = _friend_bar_press


async def app_gifts(app):
    await app.check_gifts()


class PlusCircle(Drawn):
    """The small grey ＋ circle next to 「好友列表」."""

    def __init__(self, t, on_press, size=40):
        super().__init__(t, height=size, width=size, on_press=on_press)

    def paint(self, p, w, h):
        r = min(w, h) / 2 - 1
        p.circle(w / 2, h / 2, r, "#EAEAEA" if not self.t.get("dark") else self.t["card"])
        s = r * 0.45
        ink = self.t["sub"]
        p.line(w / 2 - s, h / 2, w / 2 + s, h / 2, ink, 1.6)
        p.line(w / 2, h / 2 - s, w / 2, h / 2 + s, ink, 1.6)


class PeoplePicker(Drawn):
    """我 + friends as circles; a coloured ring = their schedule is shown. Tap to toggle.

    Five per row in a fixed grid, so the height doesn't depend on the width.
    """

    PER_ROW, ROW_H, R = 5, 92, 24

    def __init__(self, t, people, selected, on_toggle):
        rows = max(1, math.ceil(len(people) / self.PER_ROW))
        super().__init__(t, height=rows * self.ROW_H)
        self.people, self.selected, self.on_toggle = people, selected, on_toggle
        self.spots = []

    def paint(self, p, w, h):
        t = self.t
        slot = w / self.PER_ROW
        self.spots = []
        for i, (key, name, color, avatar) in enumerate(self.people):
            cx = slot * (i % self.PER_ROW + 0.5)
            cy = self.ROW_H * (i // self.PER_ROW) + 6 + self.R
            if avatar is not None:
                p.circle(cx, cy, self.R, "#FFFFFF")
                draw_in_circle(p, avatar, cx, cy, self.R, fill=1.0)
            else:
                p.circle(cx, cy, self.R, "#EAEAEA" if not t.get("dark") else t["card"])
            if key in self.selected:
                p.arc(cx, cy, self.R + 2, 0, 2 * math.pi, color, 3.5)
            p.text(p.fit(name, slot - 6, font(11)), cx, cy + self.R + 18, t["sub"], font(11),
                   center=True)
            self.spots.append((cx, cy, key))

    def press(self, x, y):
        for cx, cy, key in self.spots:
            if (x - cx) ** 2 + (y - cy) ** 2 <= (self.R + 10) ** 2:
                self.on_toggle(key)
                return


class JointDay(Drawn):
    """「12/21 週一」 and that day's items of everyone shown, each with its person's colour."""

    HEAD, ROW = 54, 52

    def __init__(self, t, day, items, last=False):
        super().__init__(t, height=self.HEAD + max(1, len(items)) * self.ROW + 18)
        self.day, self.items, self.last = day, items, last  # items: [(task, colour, who)]

    def paint(self, p, w, h):
        t = self.t
        d = self.day
        p.text(f"{d.month}/{d.day} 週{WEEKDAY_CN[d.weekday()]}", 8, self.HEAD / 2,
               t["sub"], font(18, bold=True))
        y = self.HEAD
        if not self.items:
            p.text("沒有安排", 10, y + self.ROW / 2 - 8, t["line"], font(12))
        for task, color, who in self.items:
            bh = self.ROW - 10
            fill = "#FFFFFF" if not t.get("dark") else t["card"]
            p.rect(6, y, w - 12, bh, fill)
            p.outline(6, y, w - 12, bh, t["line"] if t.get("dark") else "#D6D6D6", 0, 1)
            p.rect(6, y, 12, bh, color)
            right = f"{task.time}  {who}" if task.time else who
            rf = font(10)
            rw = p.width(right, rf)
            tf = font(13)
            ink = t["title"] if t.get("dark") else "#222222"
            p.text(p.fit(task.title, w - 60 - rw, tf), 32, y + bh / 2, ink, tf)
            p.text(right, w - 18 - rw, y + bh / 2, t["sub"], rf)
            y += self.ROW
        if not self.last:
            p.line(0, h - 4, w, h - 4, t["line"])


# ---------------------------------------------------------------- free time

def common_free(day, task_lists, start_hour, end_hour, now=None, min_minutes=FREE_MIN):
    """[(start, end)] minutes-of-day when nobody in `task_lists` has a timed item on `day`."""
    lo, hi = start_hour * 60, end_hour * 60
    if now is not None and day == now.date():
        lo = max(lo, (now.hour * 60 + now.minute + 29) // 30 * 30)  # from the next half hour
    busy = []
    for tasks in task_lists:
        for task in items_on(tasks, day):
            if task.time:
                h, m = (int(x) for x in task.time.split(":"))
                busy.append((h * 60 + m, h * 60 + m + (task.minutes or 60)))
    free, cursor = [], lo
    for start, end in sorted(busy):
        if start > cursor and start - cursor >= min_minutes:
            free.append((cursor, min(start, hi)))
        cursor = max(cursor, end)
        if cursor >= hi:
            break
    if hi - cursor >= min_minutes:
        free.append((cursor, hi))
    return [(s, e) for s, e in free if e - s >= min_minutes]


def hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


# ---------------------------------------------------------------- the page

class FriendsPage:
    """Builds the 好友 page and keeps its data; `app` is the BuffUrLife app."""

    def __init__(self, app):
        self.app, self.t = app, app.t
        self.tab = 0  # 0 = 好友, 1 = 行事曆
        self.me = None  # my profile row (message, milk)
        self.friends = []  # friends' profile rows
        self.error = None
        self.loading = False
        self.loaded_at = None
        self.selected = {"me"}  # whose schedule the 行事曆 shows (friends added on load)
        self.view = "month"
        self.month = date.today().replace(day=1)
        self.week_start = date.today() - timedelta(days=date.today().weekday())
        self.free = None  # the last 共同空檔 result: [(day, [(start, end)])]
        self.adding = False
        self.editing_message = False
        self.pushed = None  # what was last uploaded (to skip unchanged uploads)

    # ---- building

    def build(self):
        t = self.t
        page = self.app.page_box()
        seg = Segmented(t, ["好友", "行事曆"], self.tab, self.on_tab)
        self.body = self.app.column(gap=10)
        page.add(seg.canvas, self.body)
        self.refresh()
        return page

    def on_tab(self, index):
        self.tab = index
        self.free = None
        self.refresh()
        self.app.scroll.vertical_position = 0

    @batched
    def refresh(self):
        self.body.clear()
        if not self.app.account.signed_in:
            self.build_signed_out()
        elif self.tab == 0:
            self.build_list()
        else:
            self.build_calendar()

    def build_signed_out(self):
        app, t = self.app, self.t
        self.body.add(app.label("登入後就能加好友、互相留言，還能把大家的行程疊在一起找共同空檔。",
                                13, color=t["sub"], align="center", margin=(24, 8, 8, 8)))
        login = Pill(t, "登入 / 建立帳號", height=48, size=15, width=220, bg=t["accent"],
                     fg=t["accent_text"], on_press=lambda w: app.show_login())
        self.body.add(app.centered(login.canvas))

    def reset(self):
        """Signed out (or another account signed in): forget the loaded friends."""
        self.me, self.friends, self.error, self.loaded_at = None, [], None, None
        self.selected, self.pushed, self.free = {"me"}, None, None

    def status_text(self):
        if self.error:
            return self.error
        if self.loading and self.loaded_at is None:
            return "讀取好友中…"
        return ""

    # ---- tab 1: 好友列表

    def build_list(self):
        app, t = self.app, self.t
        s = app.store.settings
        title = app.label("好友列表", 18, bold=True, color=t["sub"], flex=1)
        header = toga.Box(children=[title, PlusCircle(t, lambda w: self.toggle_adding()).canvas],
                          style=Pack(direction=ROW, background_color=t["bg"], margin=(8, 4, 0, 4)))
        line = toga.Box(style=Pack(height=1, background_color=t["sub"]))
        self.body.add(header, line)
        if app.account.signed_in:
            self.body.add(app.label(f"我的帳號：{app.account.name}　朋友輸入這個名稱就能加你", 11,
                                    color=t["sub"], margin=(4, 4, 0, 4)))
        if self.adding:
            self.code_input = toga.TextInput(placeholder="輸入朋友的帳號名稱",
                                             style=app.input_style(flex=1))
            row = toga.Box(children=[
                self.code_input,
                toga.Button("加入", on_press=lambda w: asyncio.ensure_future(self.on_add())),
                toga.Button("取消", on_press=lambda w: self.toggle_adding()),
            ], style=Pack(direction=ROW, gap=8, background_color=t["bg"], margin_top=6))
            self.body.add(row)
        status = self.status_text()
        if status:
            self.body.add(app.label(status, 11, color="#C0392B" if self.error else t["sub"],
                                    margin=(6, 4, 0, 4)))
        me = self.me or {}
        bars = app.column(gap=14, margin_top=10)
        bars.add(FriendBar(t, s.get("user_name") or "我", me.get("message", ""),
                           me.get("milk", 0), app.avatar_image(), is_me=True,
                           on_press=lambda w: self.toggle_message()).canvas)
        if self.editing_message:
            self.message_input = toga.TextInput(value=me.get("message", ""),
                                                placeholder="想對朋友說什麼？（60 字內）",
                                                style=app.input_style(flex=1))
            bars.add(toga.Box(children=[
                self.message_input,
                toga.Button("儲存", on_press=lambda w: asyncio.ensure_future(self.on_save_message())),
                toga.Button("取消", on_press=lambda w: self.toggle_message()),
            ], style=Pack(direction=ROW, gap=8, background_color=t["bg"])))
        for friend in self.friends:
            bars.add(FriendBar(t, friend.get("name") or friend.get("username", ""),
                               friend.get("message", ""), friend.get("milk", 0),
                               avatar.image_from_text(friend.get("avatar")),
                               on_milk=lambda f=friend: app.open_gifts(f)).canvas)
        self.body.add(bars)
        if self.loaded_at is not None and not self.friends and not self.error:
            self.body.add(app.label("還沒有好友。按右上角的 ＋，輸入朋友的帳號名稱加好友。", 11,
                                    color=t["sub"], align="center", margin_top=8))

    def toggle_adding(self):
        self.adding = not self.adding
        self.refresh()

    def toggle_message(self):
        self.editing_message = not self.editing_message
        self.refresh()

    async def on_add(self):
        code = self.code_input.value
        try:
            user_id = await self.ensure_identity()
            friend = await self.run(social.add_friend, user_id, code)
        except social.SocialError as e:
            await self.app.main_window.dialog(toga.ErrorDialog("加好友", str(e)))
            return
        self.adding = False
        if friend["id"] not in {f["id"] for f in self.friends}:
            self.friends.append(friend)
        self.selected.add(friend["id"])
        self.refresh()
        await self.app.main_window.dialog(toga.InfoDialog(
            "加好友", f"已經和「{friend.get('name') or friend['code']}」成為好友！"))

    async def on_save_message(self):
        message = (self.message_input.value or "").strip()[:60]
        try:
            user_id = await self.ensure_identity()
            await self.run(social.update_profile, user_id, message=message)
        except social.SocialError as e:
            await self.app.main_window.dialog(toga.ErrorDialog("留言", str(e)))
            return
        self.me = dict(self.me or {}, message=message)
        self.editing_message = False
        self.refresh()

    # ---- tab 2: 行事曆

    def people(self):
        """[(key, name, colour, avatar)]: me first, then friends."""
        out = [("me", "我", PERSON_COLORS[0], self.app.avatar_image())]
        for i, friend in enumerate(self.friends):
            out.append((friend["id"], friend.get("name") or friend.get("username", ""),
                        PERSON_COLORS[(i + 1) % len(PERSON_COLORS)],
                        avatar.image_from_text(friend.get("avatar"))))
        return out

    def shown(self):
        """[(name, colour, tasks)] for everyone selected."""
        out = []
        for key, name, color, _ in self.people():
            if key not in self.selected:
                continue
            if key == "me":
                tasks = [x for x in self.app.store.tasks if x.day]
            else:
                friend = next(f for f in self.friends if f["id"] == key)
                tasks = social.tasks_from_shared(friend.get("schedule"))
            out.append((name, color, tasks))
        return out

    def joint_tasks(self):
        """Everyone's tasks as one list for the month view; each copy knows its colour."""
        joint = []
        for name, color, tasks in self.shown():
            for task in tasks:
                item = copy.copy(task)
                item.owner_color, item.owner = tint(color), name
                joint.append(item)
        return joint

    def day_items(self, day):
        items = []
        for name, color, tasks in self.shown():
            for task in items_on(tasks, day):
                items.append((task, color, name))
        items.sort(key=lambda i: i[0].time or "99:99")
        return items

    def build_calendar(self):
        app, t = self.app, self.t
        picker = PeoplePicker(t, self.people(), self.selected, self.on_toggle_person)
        self.body.add(picker.canvas)
        mode = Segmented(t, ["月", "週"], 0 if self.view == "month" else 1, self.on_view)
        mode.canvas.style.width = 110

        def with_mode(header):  # the month / week header, with the 月 | 週 switch beside it
            header.canvas.style.flex = 1
            return toga.Box(children=[header.canvas, mode.canvas],
                            style=Pack(direction=ROW, gap=8, background_color=t["bg"]))
        status = self.status_text()
        if status:
            self.body.add(app.label(status, 11, color="#C0392B" if self.error else t["sub"]))
        if self.view == "month":
            header = ArrowHeader(t, f"{MONTHS_CN[self.month.month - 1]} {self.month.year}",
                                 lambda: self.shift(-1), lambda: self.shift(1))
            month = MonthView(t, self.joint_tasks, self.on_day,
                              color_of=lambda task: getattr(task, "owner_color", t["pill"]))
            month.month = self.month
            month.selected = getattr(self, "picked_day", date.today())
            self.body.add(with_mode(header), month.canvas)
            day = month.selected
            self.body.add(JointDay(t, day, self.day_items(day), last=True).canvas)
        else:
            end = self.week_start + timedelta(days=6)
            header = ArrowHeader(t, f"{self.week_start.month}/{self.week_start.day} – "
                                    f"{end.month}/{end.day}",
                                 lambda: self.shift(-1), lambda: self.shift(1))
            self.body.add(with_mode(header))
            days = [self.week_start + timedelta(days=i) for i in range(7)]
            busy = [(d, self.day_items(d)) for d in days]
            busy = [(d, items) for d, items in busy if items]
            if not busy:
                self.body.add(app.label("這週大家都沒有安排", 12, color=t["sub"], align="center"))
            for i, (d, items) in enumerate(busy):
                self.body.add(JointDay(t, d, items, last=i == len(busy) - 1).canvas)
        find = Pill(t, "尋找共同空檔", height=46, size=14, width=220,
                    on_press=lambda w: self.on_find_free())
        self.body.add(app.centered(find.canvas))
        if self.free is not None:
            self.body.add(self.free_view())

    def on_toggle_person(self, key):
        if key in self.selected:
            self.selected.discard(key)
        else:
            self.selected.add(key)
        self.free = None
        self.refresh()

    def on_view(self, index):
        self.view = "month" if index == 0 else "week"
        self.free = None
        self.refresh()

    def on_day(self, day):
        self.picked_day = day
        if (day.year, day.month) != (self.month.year, self.month.month):
            self.month = day.replace(day=1)
        self.refresh()

    def shift(self, step):
        if self.view == "month":
            index = self.month.year * 12 + self.month.month - 1 + step
            self.month = date(index // 12, index % 12 + 1, 1)
        else:
            self.week_start += timedelta(weeks=step)
        self.free = None
        self.refresh()

    def on_find_free(self):
        """Common free time of everyone shown: the week shown (week view) or the next 7
        days (month view), within the settings' day hours."""
        s = self.app.store.settings
        lists = [tasks for _, _, tasks in self.shown()]
        if self.view == "week":
            days = [self.week_start + timedelta(days=i) for i in range(7)]
        else:
            days = [date.today() + timedelta(days=i) for i in range(7)]
        now = datetime.now()
        days = [d for d in days if d >= now.date()]
        self.free = [(d, common_free(d, lists, int(s["day_start"]), int(s["day_end"]), now))
                     for d in days]
        self.refresh()
        self.app.loop.call_later(0.05, self.app.reveal, self.body.children[-1], 160, self.app.FRIENDS)

    def free_view(self):
        app, t = self.app, self.t
        box = app.column(gap=4)
        who = "、".join(name for name, _, _ in self.shown()) or "（沒有選人）"
        box.add(app.label(f"共同空檔（{who}，至少 {FREE_MIN} 分鐘）", 13, bold=True))
        lines = [f"{d.month}/{d.day} 週{WEEKDAY_CN[d.weekday()]}　"
                 + "、".join(f"{hhmm(a)}–{hhmm(b)}" for a, b in slots)
                 for d, slots in self.free if slots]
        if not lines:
            box.add(app.label("這段時間找不到大家都有空的時段", 12, color=t["sub"]))
        for line in lines:
            box.add(app.label(line, 12, color=t["title"]))
        return box

    # ---- data

    async def run(self, func, *args, **kwargs):
        return await asyncio.get_running_loop().run_in_executor(None, lambda: func(*args, **kwargs))

    async def ensure_identity(self):
        """The signed-in account's id (its profile is made on first use)."""
        app = self.app
        account = app.account
        if not account.signed_in:
            raise social.SocialError("登入後才能加好友、看好友的行程。")
        s = app.store.settings
        user_id = account.session["user_id"]
        if s.get("profile_for") != user_id:
            await self.run(social.ensure_profile, user_id, account.session.get("email"),
                           s.get("user_name") or "")
            s["profile_for"] = user_id
            app.store.save()
        return user_id

    def on_show(self):
        """Entering the page: load friends if the data is old (in the background)."""
        stale = (self.loaded_at is None
                 or (datetime.now() - self.loaded_at).total_seconds() > REFRESH_AFTER)
        if stale and not self.loading:
            asyncio.ensure_future(self.load())

    async def load(self):
        if not social.configured():
            self.error = "還沒設定 Supabase，好友功能暫時不能用。"
            self.refresh()
            return
        if not self.app.account.signed_in:
            self.refresh()  # shows 「登入」 instead
            return
        self.loading = True
        try:
            user_id = await self.ensure_identity()
            await self.push_schedule(force=False)
            me, friends = await self.run(lambda: (social.get_profile(user_id),
                                                  social.friends(user_id)))
            new = {f["id"] for f in friends} - {f["id"] for f in self.friends}
            self.me, self.friends, self.error = me, friends, None
            self.selected |= new  # newly seen friends start shown
            self.loaded_at = datetime.now()
            asyncio.ensure_future(app_gifts(self.app))  # TEMP receiving
        except social.SocialError as e:
            self.error = str(e)
        finally:
            self.loading = False
        self.refresh()

    async def push_schedule(self, force=False):
        """Upload my name and schedule for friends to see (skipped if unchanged)."""
        if not social.configured() or not self.app.account.signed_in:
            return
        app = self.app
        s = app.store.settings
        shared = social.schedule_for_sharing(app.store.tasks)
        payload = {"name": s.get("user_name") or "", "schedule": shared}
        if not force and payload == self.pushed:
            return
        user_id = await self.ensure_identity()
        await self.run(social.update_profile, user_id, **payload)
        self.pushed = payload

    def schedule_push(self):
        """Tasks or the name changed: upload them a little later (errors stay quiet here;
        the page shows them when opened)."""
        async def push():
            try:
                await self.push_schedule()
            except social.SocialError:
                pass
        asyncio.ensure_future(push())
