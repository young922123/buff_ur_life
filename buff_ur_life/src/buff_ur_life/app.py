"""
輕日常 buff_ur_life — 把腦袋裡的事丟給 AI（Claude）整理、排程，還有一隻陪你的寵物。
"""

import asyncio
import copy
import math
import os
import random
import shutil
import sys
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import toga
from toga.style.pack import BOLD, CENTER, COLUMN, ROW, Pack

from . import android_pet, android_widgets, assets, avatar, ios, macos, notify, pet, pet_overlay, social, streak, windows_tray
from .batching import batch_layout, batched, frozen_window, set_widths_with_one_layout
from .account import Account
from .friends import FriendsPage
from .gifts import GiftFlow, received_text
from .login import LoginScreen
from .mood_scene import MoodScene
from .tutorial import Tutorial
from . import theme as themes
from .ai import PlanError, apply_plan, make_plan
from .calendar_view import DayBlock, MonthView
from .models import PRIORITY_LABEL, Task
from .scheduler import WEEKDAY_CN, due_between, fmt_day, fmt_header, items_on, subtitle
from .settings_widgets import (
    AvatarView, ChoiceRow, CirclePicker, PetPicker, ToggleRow, ValueRow, draw_pet, draw_theme,
)
from .storage import Store
from .widgets import (
    AIProgress, ArrowHeader, Drawn, Heading, NavBar, PetView, Pill, RoundButton, DesktopPet, Segmented,
    IconCircle, Painter, SplashScreen, TaskCard, font, pause_warming, repaint_stale,
    reserve_scrollbar, warm_up, StreakBadge,
)

HOME, SCHEDULE, ADD, MOOD, FRIENDS = range(5)  # the pages; 設定 is its own screen (⚙ on 主頁)
KINDS = {"彈性任務（讓 AI 排時間）": "flex", "固定行程（上課、考試…）": "fixed"}
PRIORITY_CHOICES = {v: k for k, v in PRIORITY_LABEL.items()}
DUMP_PLACEHOLDER = (
    "輸入內容…\n"
    "想到什麼就打什麼，AI 會拆成任務並建議時間，確認後才加入行程。\n"
    "例：離散數學作業週日23:59要交很重要、下週一交程設作業、"
    "有空整理書桌、每週二10點到12點上機考、運動三次"
)


def press_win_h():
    """Windows 的語音輸入（Win+H），會把你說的話打進目前選取的輸入框。"""
    import ctypes

    user32 = ctypes.windll.user32
    vk_lwin, vk_h, keyup = 0x5B, 0x48, 0x0002
    user32.keybd_event(vk_lwin, 0, 0, 0)
    user32.keybd_event(vk_h, 0, 0, 0)
    user32.keybd_event(vk_h, 0, keyup, 0)
    user32.keybd_event(vk_lwin, 0, keyup, 0)


def valid_date(text):
    text = (text or "").strip().replace("/", "-")
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise ValueError(f"日期「{text}」看不懂，請用 2026-11-20 這種格式")


def valid_time(text):
    text = (text or "").strip().replace("：", ":")
    if not text:
        return None
    try:
        h, m = (int(x) for x in text.split(":"))
        if 0 <= h < 24 and 0 <= m < 60:
            return f"{h:02d}:{m:02d}"
    except ValueError:
        pass
    raise ValueError(f"時間「{text}」看不懂，請用 14:30 這種格式")


class PageDragger:
    """Desktop: drag the pages sideways with the mouse, like a phone's home screen.

    Canvases report press / drag / release (widgets.Drawn); the pointer is read in screen
    coordinates because the canvas under it moves along with the pages.
    """

    START = 10  # logical px sideways before a press turns into a page drag

    def __init__(self, app, pointer_x):
        self.app, self.pointer_x = app, pointer_x
        self.start, self.active, self.samples = None, False, []

    def down(self):
        self.start, self.active = self.pointer_x(), False
        self.samples = [(time.monotonic(), self.start)]

    def drag(self, vertical=0):
        if self.start is None:
            return False
        x = self.pointer_x()
        self.samples = (self.samples + [(time.monotonic(), x)])[-8:]
        dx = x - self.start
        if not self.active:
            if abs(dx) < self.START or abs(dx) < vertical * 1.2:
                return False  # still a tap, or scrolling the page up / down
            self.active = True
            self.app.begin_page_drag()
        self.app.drag_pages(dx)
        return True

    def release(self):
        if not self.active:
            return
        now = time.monotonic()
        t1, x1 = self.samples[-1]
        t0, x0 = next(((t, x) for t, x in reversed(self.samples) if t1 - t >= 0.04),
                      self.samples[0])
        velocity = (x1 - x0) / (t1 - t0) if t1 > t0 else 0.0
        if now - t1 > 0.12:
            velocity = 0.0  # the mouse stopped before it was let go: no flick
        self.cancel()
        self.app.settle_pages(velocity, self.app.drag_start_page)

    def cancel(self):
        self.start, self.active = None, False


class BuffUrLife(toga.App):
    def startup(self):
        # BUFF_UR_LIFE_DATA lets you try the app with a separate data file
        data_path = os.environ.get("BUFF_UR_LIFE_DATA") or self.paths.data / "buff_ur_life.json"
        self.tray = None  # Windows: the tray icon (made once the app is up)
        if windows_tray.supported(self):
            self.instance = windows_tray.SingleInstance(data_path)
            if not self.instance.first:  # already running, maybe in the tray: show that one
                self.instance.signal()
                windows_tray.quit_second_copy()
        self.store = Store(data_path)
        self.account = Account(self)  # 帳號: signing in, the cloud backup
        self.take_widget_toggles(built=False)  # tasks checked off on the Android widget
        self.page = HOME
        self.schedule_tab = 0  # 0 = 週計劃, 1 = 月計劃
        self.mood_tab = 0  # 0 = 好情緒罐罐, 1 = 壞情緒廢紙簍
        self.week_start = self.today - timedelta(days=self.today.weekday())
        self.last_new = []  # ids of the tasks the last AI run created (新增頁的結果)
        self.plan_warnings = []
        self.pending_plan = None
        self.pending_existing_tasks = []
        self.pending_original_tasks = []
        self.pending_existing_ids = set()
        self.pending_deletions = []  # [(task, reason)] the AI's draft wants to delete
        self.pending_delete_ids = set()  # of those, the ones still switched on
        self.pending_dump = ""
        self.editing = None  # (task, is_new) while the editor is open
        self.busy = False
        self.reminded = None

        self.main_window = toga.MainWindow(title="輕日常", size=(430, 820))
        macos.slim_scroll_bars(self)
        if self.SPLASH_TIME <= 0:  # (tests) no loading screen: build right away
            self.build_ui()
            self.main_window.show()
            self.finish_startup()
            return
        # The loading screen first, so the window opens at once; the pages are built a
        # moment later, behind it.
        self.main_window.content = SplashScreen().canvas
        self.main_window.show()
        self.loop.create_task(self.build_behind_splash())

    SPLASH_TIME = 1.2  # s, roughly, the loading screen stays up at least
    BUILD_GUESS = 0.4  # s building the pages usually takes (it happens behind the screen)

    async def build_behind_splash(self):
        # a short pause so the loading screen paints (and doesn't just flash), then build:
        # the screen stays up while the pages are built and is replaced when they're ready
        await asyncio.sleep(max(0.05, self.SPLASH_TIME - self.BUILD_GUESS))
        self.build_ui()  # ends by putting the app in the window, in place of the screen
        self.finish_startup()

    def finish_startup(self):
        if self.floating_pet():
            self.desk_pet.start(shown=self.page != HOME)
        if ios.supported(self):
            ios.watch_keyboard(self)
        if android_widgets.supported():
            self.main_window.on_show = lambda w, **kw: self.take_widget_toggles()
            self.main_window.on_hide = lambda w, **kw: self.update_widgets()
        if windows_tray.supported(self):
            self.tray = windows_tray.Tray(self, self.on_tray_hide, self.on_tray_show)
            self.loop.create_task(self.watch_second_copy())
        self.loop.create_task(self.reminder_loop())
        self.loop.create_task(self.watch_day())
        self.play_streak()  # (a task checked off on the widget started today's)
        self.loop.call_later(1.0, self.update_notifications)
        if self.account.signed_in:
            self.loop.create_task(self.sync_at_start())
        if not self.account.signed_in and not self.store.settings.get("login_skipped"):
            self.show_login()  # 登入 first; the tutorial follows it
        elif not self.store.settings.get("tutorial_done"):
            self.show_tutorial()  # first launch

    # ------------------------------------------------------------ Android 桌面小工具

    def take_widget_toggles(self, built=True):
        """Take over the tasks checked off on the home-screen widget while we were away.
        built: the pages exist (else this is the start, and they are built afterwards)."""
        try:
            toggles = android_widgets.take_toggles()
        except Exception:
            traceback.print_exc()
            return
        changed = [x for x in self.store.tasks
                   if x.id in toggles and x.done != bool(toggles[x.id])]
        # (the widget shows each day's own tasks: one checked off yesterday counts for then)
        for task in sorted(changed, key=lambda x: x.day or ""):
            day = min(date.fromisoformat(task.day), self.today) if task.day else None
            if built:
                self.toggle_task(task, credit_day=day)
            else:
                self.mark_task(task, credit_day=day)
        if changed and not built:
            self.store.save()

    def update_widgets(self):
        self.take_widget_toggles()  # first, or our older data would undo them
        try:
            android_widgets.update(self.store.tasks, self.today, self.t)
        except Exception:
            traceback.print_exc()

    # ------------------------------------------------------------ Windows 系統匣

    def on_tray_hide(self):
        """The window was closed: the app goes on in the tray (said once)."""
        self._pet_was_shown = self.floating_pet() and self.desk_pet.shown
        if self._pet_was_shown:
            self.desk_pet.set_shown(False)  # its own little window: hide it too
        if not self.store.settings.get("tray_hint_shown"):
            self.store.settings["tray_hint_shown"] = True
            self.store.save()
            self.tray.notify("輕日常還在這裡", "關掉視窗後，提醒還是會準時通知你。\n"
                                               "點右下角的圖示打開；按右鍵可以結束。")

    def on_tray_show(self):
        if getattr(self, "_pet_was_shown", False):
            self._pet_was_shown = False
            self.desk_pet.set_shown(True)
            self.reanchor_pet()

    async def watch_second_copy(self):
        while True:
            await asyncio.sleep(0.5)
            if self.instance.signalled():
                self.tray.show_window()

    def on_exit(self):
        if self.tray is not None:
            self.tray.remove()
        return True

    async def sync_at_start(self):
        """Signed in: back up what changed here, or take the account's newer backup."""
        if await self.account.sync_at_start():
            self.rebuild_for_new_data()
        await self.check_gifts()

    # ------------------------------------------------------------ 送牛奶 / 小卡片

    def open_gifts(self, friend):
        """The milk on a friend's bar: the 送牛奶 screens, in place of the app."""
        self.gift_flow = GiftFlow(self, friend, self.close_gifts)
        self._gift_dragger, Drawn.page_dragger = Drawn.page_dragger, None
        if self.floating_pet():
            self.desk_pet.set_shown(False)
        with frozen_window(self.main_window):
            self.main_window.content = self.gift_flow.box

    def close_gifts(self):
        self.gift_flow = None
        Drawn.page_dragger = getattr(self, "_gift_dragger", None)
        with frozen_window(self.main_window):
            self.main_window.content = self.root_box
        if self.floating_pet():
            self.desk_pet.set_shown(self.page != HOME)
        self.loop.call_soon(lambda: (self.fit_pages(force=True),
                                     self.show_page(self.page, animate=False),
                                     self.reanchor_pet(), self.repaint_pages()))

    async def check_gifts(self):
        """TEMP receiving (the real design comes later): each gift you haven't seen
        pops up once, then it's marked read."""
        if not self.account.signed_in or getattr(self, "_checking_gifts", False):
            return
        self._checking_gifts = True
        try:
            user_id = self.account.session["user_id"]
            gifts = await self.account.run(social.unread_gifts, user_id)
            for gift in gifts:
                title, text = received_text(gift)
                await self.main_window.dialog(toga.InfoDialog(title, text))
            await self.account.run(social.mark_gifts_read, [g["id"] for g in gifts])
        except social.SocialError:
            pass  # (no gifts table yet, offline...): try again next time
        finally:
            self._checking_gifts = False

    def rebuild_for_new_data(self):
        """The data was replaced (signed in, a newer backup): rebuild every page with it."""
        self.week_start = self.today - timedelta(days=self.today.weekday())
        self.last_new, self.plan_warnings = [], []
        self.friends_page.reset()
        if getattr(self, "tutorial", None) is None and getattr(self, "login", None) is None:
            with frozen_window(self.main_window):
                self.build_ui()

    # ------------------------------------------------------------ 登入 / 建立新帳號

    def show_login(self, mode="login"):
        """The 登入 screen in place of the app (first start, or 設定 ›「登入」)."""
        if getattr(self, "login", None) is not None:
            return
        self.login = LoginScreen(self, self.close_login, mode)
        self.match_theme(white=True)  # (these screens are white)
        self._login_dragger, Drawn.page_dragger = Drawn.page_dragger, None
        if self.floating_pet():
            self.desk_pet.set_shown(False)
        with frozen_window(self.main_window):
            self.main_window.content = self.login.box

    def close_login(self, signed_in):
        self.login = None
        self.match_theme()
        Drawn.page_dragger = getattr(self, "_login_dragger", None)
        with frozen_window(self.main_window):
            if signed_in:  # the data may be the account's now: rebuild everything
                self.friends_page.reset()
                self.build_ui()  # (puts the app -- or the open settings -- back)
            else:
                self.main_window.content = (self.settings_screen
                                            if getattr(self, "settings_open", False)
                                            else self.root_box)
        if self.floating_pet() and not getattr(self, "settings_open", False):
            self.desk_pet.set_shown(self.page != HOME)
        self.loop.call_soon(lambda: (self.fit_pages(force=True),
                                     self.show_page(self.page, animate=False),
                                     self.reanchor_pet(), self.repaint_pages()))
        if not self.store.settings.get("tutorial_done"):
            self.loop.call_soon(self.show_tutorial)

    async def on_sign_out(self):
        if not await self.main_window.dialog(toga.ConfirmDialog(
                "登出", "要登出嗎？這台裝置上的資料會留著，登入後會再和雲端同步。")):
            return
        await self.account.sign_out()
        self.friends_page.reset()
        self.rebuild_keep_scroll()

    # ------------------------------------------------------------ helpers

    def match_theme(self, white=False):
        """macOS / iOS: native controls in the theme's look (white: the login screens)."""
        dark = not white and self.t.get("dark")
        macos.match_appearance(self.main_window, dark)
        ios.match_theme(self.main_window, dark, "#FFFFFF" if white else self.t["bg"])

    def make_android_pet(self):
        """Create the floating Android cat; False (use the pet row instead) if that fails."""
        try:
            self.desk_pet = android_pet.AndroidPetOverlay(self, self.t)
            return True
        except Exception:
            traceback.print_exc()
            return False

    def floating_pet(self):
        """Is the bottom cat floating over the pages rather than in a row? (MacPetOverlay
        is an AndroidPetOverlay with macOS's native calls.)"""
        return isinstance(getattr(self, "desk_pet", None),
                          (pet_overlay.PetOverlay, android_pet.AndroidPetOverlay))

    @property
    def today(self):
        return date.today()

    @property
    def species(self):
        return assets.species(self.store.settings["pet"])

    @property
    def mood(self):
        return self.store.moods.get(self.today.isoformat(), "normal")

    def jar_label(self, text):
        """A memory in the 好情緒罐罐 list (inside a card with 16 px side margins)."""
        label = toga.Label("", style=Pack(font_size=12, color=self.t["title"],
                                          background_color=self.t["card"]))
        self.set_text(label, text, 12, indent=32)
        return label

    def label(self, text, size=12, bold=False, color=None, align=None, indent=0, **style):
        """A text label that breaks long text into lines (toga labels don't wrap)."""
        indent += self._side_margins(style)
        style = dict(font_size=size, color=color or self.t["heading"],
                     background_color=self.t["bg"], **style)
        if bold:
            style["font_weight"] = BOLD
        if align:
            style["text_align"] = align
        label = toga.Label("", style=Pack(**style))
        self.set_text(label, text, size, bold, indent)
        return label

    @staticmethod
    def _side_margins(style):
        """Left + right margin given in a Pack style dict."""
        margin = style.get("margin", 0)
        if isinstance(margin, (tuple, list)):
            sides = {4: margin[1] + margin[3] if len(margin) == 4 else 0,
                     3: 2 * margin[1], 2: 2 * margin[1], 1: 2 * margin[0]}
            total = sides.get(len(margin), 0)
        else:
            total = 2 * (margin or 0)
        return total + style.get("margin_left", 0) + style.get("margin_right", 0)

    def text_room(self, indent=0):
        """How wide a line of text can be on a page (page margins, scroll bar, `indent`)."""
        width = getattr(self, "page_width", 0) or self.main_window.size[0] - 16
        return max(80, width - 52 - 22 - indent)

    def wrap_text(self, text, size=12, bold=False, indent=0):
        """`text` with line breaks added so every line fits the page."""
        if not text:
            return text or ""
        measurer = self.__dict__.get("_measurer")
        if measurer is None:  # an off-screen canvas, only used to measure text
            measurer = self._measurer = Painter(toga.Canvas())
        return "\n".join(measurer.wrap(str(text), self.text_room(indent), font(size, bold), 0))

    def set_text(self, label, text, size=12, bold=False, indent=0):
        """Set a label's text broken into lines that fit; re-wrapped if the window resizes."""
        label.text = self.wrap_text(text, size, bold, indent)
        self.__dict__.setdefault("_wrapped", {})[id(label)] = (label, text, size, bold, indent)

    def rewrap_labels(self):
        for label, text, size, bold, indent in list(self.__dict__.get("_wrapped", {}).values()):
            label.text = self.wrap_text(text, size, bold, indent)

    def column(self, gap=12, **style):
        return toga.Box(style=Pack(direction=COLUMN, gap=gap, background_color=self.t["bg"],
                                   **style))

    def centered(self, *widgets):
        def spacer():
            return toga.Box(style=Pack(flex=1, background_color=self.t["bg"]))

        return toga.Box(
            children=[spacer(), *widgets, spacer()],
            style=Pack(direction=ROW, background_color=self.t["bg"]),
        )

    def input_style(self, **style):
        return Pack(background_color=self.t["input_bg"], color=self.t["input_text"],
                    font_size=12, **style)

    @staticmethod
    def hide_scroll_bars(scroll):
        """Phone (Android): no scroll bars on the pages — they still scroll by finger.

        Toga's Android ScrollContainer is a native ScrollView holding a
        HorizontalScrollView; both draw their own bar. Other platforms are left alone.
        """
        impl = scroll._impl
        for name in ("vScrollView", "hScrollView"):
            view = getattr(impl, name, None)
            if view is not None:
                view.setVerticalScrollBarEnabled(False)
                view.setHorizontalScrollBarEnabled(False)
        ios.tune_scroll(scroll)

    CAT_ROOM = 110  # px of blank space under each page for the floating cat to sit in

    def with_cat_room(self, page, index):
        """`page` with blank space at the bottom, so the floating cat (which stands on the
        nav bar, over the page) never covers the last items: they can scroll up above it.
        Not on the home page (no cat there) or where the cat has its own row."""
        if index == HOME or not (pet_overlay.supported(self) or android_pet.supported(self)
                                 or macos.supported(self) or ios.supported(self)):
            return page
        return toga.Box(children=[page, toga.Box(style=Pack(height=self.CAT_ROOM,
                                                            background_color=self.t["bg"]))],
                        style=Pack(direction=COLUMN, background_color=self.t["bg"]))

    def page_box(self):
        return self.column(gap=14, margin=(28, 26, 12, 26))

    def mic_block(self, target, color):
        mic = RoundButton(self.t, "mic", 96, color,
                          lambda w: asyncio.ensure_future(self.on_mic(target)))
        box = self.column(gap=4)
        box.add(self.centered(mic.canvas),
                self.label("語音輸入", 12, color=self.t["sub"], align=CENTER))
        return box

    def status(self, text):
        for lbl in self.status_labels:
            self.set_text(lbl, text, 11)

    # ------------------------------------------------------------ layout

    def build_ui(self):
        """(Re)build every page with the current theme."""
        self.stop_slide()
        pet_view = getattr(self, "pet_view", None)
        if pet_view is not None:
            pet_view.stop_animation()
        self.t = themes.get(self.store.settings["theme"])
        self.match_theme()
        self.status_labels = []
        self.ai_progress_views = []  # the AI progress cards (新增 page, 週計劃)
        self._wrapped = {}  # labels to re-wrap when the page width changes
        if getattr(self, "friends_page", None) is None:
            self.friends_page = FriendsPage(self)  # keeps its data across theme rebuilds
        self.friends_page.t = self.t
        self.pages = [
            self.build_home(), self.build_schedule(), self.build_add(),
            self.build_mood(), self.friends_page.build(),
        ]
        self.settings_screen = self.build_settings_screen()
        # 每一頁有自己的直向捲動區，五頁並排放在一條「軌道」上，只建立、排版一次。
        # 換頁就是把軌道左右推過去（滑動動畫），不用把頁面拆下來重裝。
        width = getattr(self, "page_width", 0) or self.column_width()  # first guess
        self.scrolls = [
            toga.ScrollContainer(content=self.with_cat_room(page, i), horizontal=False,
                                 style=Pack(width=width, background_color=self.t["bg"]))
            for i, page in enumerate(self.pages)
        ]
        self.pager = toga.ScrollContainer(
            content=toga.Box(children=self.scrolls,
                             style=Pack(direction=ROW, background_color=self.t["bg"])),
            vertical=False, style=Pack(flex=1, background_color=self.t["bg"]),
        )
        self.page_width = width
        self.offset = 0  # how far the track is pushed left, in px
        self.place_track = self.track_mover()
        for scroll in [*self.scrolls, self.pager]:
            self.hide_scroll_bars(scroll)
        for scroll in self.scrolls:
            reserve_scrollbar(scroll)  # Windows: one layout per change, scroll stays put
        self.nav = NavBar(self.t, self.page, self.show_page)
        nav_box = toga.Box(children=[self.nav.canvas],
                           style=Pack(direction=COLUMN, margin=(4, 24, 14, 24),
                                      background_color=self.t["bg"]))
        rows = [self.pager, nav_box]
        # 左下角的桌面寵物，換頁時原地跑一下。Windows 上牠浮在頁面上、站在導覽列上緣，
        # 不另外佔一列（不會擋住行程）；主頁不顯示，離開主頁時由主頁的大貓變身過去。
        # 其他平台沒辦法疊放元件，就放在導覽列正上方的一列。
        if pet_overlay.supported(self):
            if self.floating_pet():
                self.desk_pet.stop_transform()
                self.desk_pet.set_theme(self.t)
            else:
                self.desk_pet = pet_overlay.PetOverlay(self, self.t)
        elif android_pet.supported(self) and self.floating_pet():
            self.desk_pet.stop_transform()
            self.desk_pet.set_theme(self.t)
        elif android_pet.supported(self) and self.make_android_pet():
            pass  # Android: native views on top of the layout
        elif macos.supported(self) or ios.supported(self):  # the same, as image views
            if self.floating_pet():
                self.desk_pet.stop_transform()
                self.desk_pet.set_theme(self.t)
            else:
                overlay = ios.IosPetOverlay if ios.supported(self) else macos.MacPetOverlay
                self.desk_pet = overlay(self, self.t)
        else:
            self.desk_pet = DesktopPet(self.t, pet_name=self.store.settings["pet"])
            rows.insert(1, toga.Box(children=[self.desk_pet.canvas],
                                    style=Pack(direction=ROW, margin=(0, 24, 0, 24),
                                               background_color=self.t["bg"])))
        self.desk_pet.RUN_TIME = self.RUN_TIME
        Drawn.on_swipe = self.swipe_page
        # The app is a phone-sized column (the design): in a wide window it stays at most
        # MAX_WIDTH wide, centred, with the background colour on both sides.
        self.app_column = toga.Box(
            children=rows, style=Pack(direction=COLUMN, width=self.column_width(),
                                      background_color=self.t["bg"]),
        )
        self.root_box = self.centered(self.app_column)
        self.root_box.style.flex = 1
        self.let_window_shrink()
        self.main_window.content = self.root_box
        if self.floating_pet():
            self.desk_pet.attach(self.nav.canvas, self.pet_view)
        # on_resize fires before toga lays the window out again, so measure a moment later;
        # while the user is still dragging the window edge, wait until they pause (re-fitting
        # five pages on every intermediate size is what made resizing crawl)
        self.main_window.on_resize = lambda window, **kw: self.debounce(
            "fit", self.RESIZE_SETTLE, self.fit_pages)
        self.refresh()
        self.fit_pages(force=True)  # put the new track on the current page
        self.show_page(self.page, animate=False)
        if getattr(self, "settings_open", False):  # rebuilt from the settings (new theme)
            self.settings_open = False
            self.open_settings(scroll_top=False)
            self._pages_drawn_hidden = True  # repaint them when the settings close

    @property
    def scroll(self):
        """The current page's scroll container (the settings' while they're open)."""
        if getattr(self, "settings_open", False):
            return self.settings_scroll
        return self.scrolls[self.page]

    FRIENDS = FRIENDS  # (for friends.py)

    # ------------------------------------------------------------ 設定（⚙ 打開的畫面）

    def build_settings_screen(self):
        """The settings page in a screen of its own, with 「‹ 返回」 at the top."""
        t = self.t
        self.settings_scroll = toga.ScrollContainer(
            content=self.build_settings(), horizontal=False,
            style=Pack(flex=1, background_color=t["bg"]))
        self.hide_scroll_bars(self.settings_scroll)
        reserve_scrollbar(self.settings_scroll)
        back = Pill(t, "‹ 返回", height=40, size=14, width=96, bold=False,
                    on_press=lambda w: self.close_settings())
        bar = toga.Box(children=[back.canvas],
                       style=Pack(direction=ROW, margin=(14, 22, 0, 22), background_color=t["bg"]))
        self.settings_column = toga.Box(
            children=[bar, self.settings_scroll],
            style=Pack(direction=COLUMN, width=self.column_width(), background_color=t["bg"]))
        screen = self.centered(self.settings_column)
        screen.style.flex = 1
        return screen

    def open_settings(self, scroll_top=True):
        """⚙ on 主頁: show the settings in place of the pages."""
        if getattr(self, "settings_open", False):
            return
        self.settings_open = True
        self.stop_slide()
        self._saved_dragger, Drawn.page_dragger = Drawn.page_dragger, None  # no page drags
        if self.floating_pet():
            self.desk_pet.set_shown(False)
        width = self.column_width()
        if self.settings_column.style.width != width:
            self.settings_column.style.width = width
        with frozen_window(self.main_window):
            self.main_window.content = self.settings_screen
            repaint_stale(self.settings_screen)
            if scroll_top:
                self.settings_scroll.vertical_position = 0

    def close_settings(self):
        if not getattr(self, "settings_open", False):
            return
        self.settings_open = False
        Drawn.page_dragger = getattr(self, "_saved_dragger", None)
        with frozen_window(self.main_window):
            self.main_window.content = self.root_box
            self.fit_pages(force=True)
            self.show_page(self.page, animate=False)
            # (pages rebuilt behind the settings -- a new pet or theme -- were drawn while
            # hidden: without this they showed squeezed into the top-left corner)
            force = getattr(self, "_pages_drawn_hidden", False)
            self.repaint_pages(force)
        self.loop.call_soon(self.repaint_pages, force)  # (again once the layout has settled)
        if self.floating_pet():
            self.desk_pet.set_shown(self.page != HOME)
            self.loop.call_soon(self.reanchor_pet)

    def repaint_pages(self, force=None):
        """Redraw the pages' pictures that were drawn while the pages weren't shown."""
        if getattr(self, "root_box", None) is None or self.main_window.content is not self.root_box:
            return  # (still hidden: done when they're shown)
        if force is None:
            force = getattr(self, "_pages_drawn_hidden", False)
        repaint_stale(self.root_box, force=force)
        self._pages_drawn_hidden = False

    def reanchor_pet(self):
        """Put the floating cat back on the nav bar after the window's content was swapped
        (settings, tutorial): the nav bar got no "moved" event, so the cat kept a stale
        position (it was off where the nav bar used to be)."""
        if self.floating_pet():
            self.desk_pet.attach(self.nav.canvas, self.pet_view)

    RESIZE_SETTLE = 0.12  # s without window-size changes before the pages are re-fitted

    MAX_WIDTH = 480  # px: the app never gets wider than a (big) phone screen

    def column_width(self):
        """How wide the app's column is: the window's width, but at most MAX_WIDTH."""
        # (the window's own content area: the root box would report the column's width
        # when the window has just got narrower than it)
        width = getattr(getattr(self.main_window._impl, "container", None), "width", 0)
        if width <= 0:  # not laid out yet (before the window is shown)
            width = self.main_window.size[0] - 16
        return min(width, self.MAX_WIDTH)

    MIN_WIDTH = 320  # px: the narrowest the window can be made (Windows)

    def let_window_shrink(self):
        """Windows: Toga makes the content's width the window's minimum width, so the
        column (fixed at its width) would stop the window from getting narrower again,
        e.g. back from maximized. Keep the minimum at MIN_WIDTH instead; the column
        follows the window in fit_pages."""
        if macos.supported(self):
            macos.let_window_shrink(self.main_window, self.MIN_WIDTH)
            return
        impl = self.main_window._impl
        container = getattr(impl, "container", None)
        native = getattr(impl, "native", None)
        if (container is None or not hasattr(native, "MinimumSize")
                or getattr(container, "_lets_shrink", False)):
            return
        def on_refresh(c):
            # (as Toga's own window.on_refresh, but with our width: setting Toga's wider
            # minimum even for a moment makes Windows widen the window for good)
            from System.Drawing import Size

            layout = impl.interface.content.layout
            size = Size(
                impl.scale_in(min(layout.min_width, self.MIN_WIDTH)) + impl._decor_width(),
                impl.scale_in(layout.min_height) + impl._top_bars_height()
                + impl._decor_height(),
            )
            if native.MinimumSize != size:
                native.MinimumSize = size

        container.on_refresh = on_refresh
        container._lets_shrink = True

    def fit_pages(self, force=False):
        """Make every page exactly as wide as the app's column (after a resize, too)."""
        column = self.column_width()
        if self.app_column.style.width != column:
            self.app_column.style.width = column  # (lays the window out again)
        settings_column = getattr(self, "settings_column", None)
        if settings_column is not None and settings_column.style.width != column:
            settings_column.style.width = column
        width = self.pager.layout.content_width
        if width <= 0:  # not laid out yet (before the window is shown)
            width = self.main_window.size[0] - 16
        # Only a real width change re-places the pages. Android reports *every* layout
        # pass as a resize (e.g. when the floating cat appears); snapping then cancelled
        # the running page slide, so pages jumped instead of sliding.
        if width != self.page_width:
            self.page_width = width
            set_widths_with_one_layout(self.scrolls, width)
            with batch_layout():
                self.rewrap_labels()
            force = True
        if force:
            self.stop_slide()
        if self.floating_pet() and hasattr(self.desk_pet, "replace"):  # macOS, iOS
            self.desk_pet.replace()  # the nav bar may have moved

    def show_page(self, index, animate=True):
        if index == ADD and self.page != ADD and not self.editing_in(ADD):
            # only rebuild when something changed: rebuilding right before the slide
            # stalled it so long that the page appeared without the animation
            self.refresh_add(force=False)
        # Start from wherever the track really is (mid-slide, or where a finger left it on
        # touch screens), and stop any running slide there without snapping back first.
        start = self.current_offset()
        self.stop_slide(snap=False)
        old, self.page = self.page, index
        self.nav.select(index)
        if index == FRIENDS and old != FRIENDS:
            self.friends_page.on_show()
        if old == ADD and index != ADD:
            # finished work on 新增 isn't kept: reset it once the slide is over (not
            # during it, so the slide doesn't stutter)
            self.loop.call_later(self.SLIDE_TIME + 0.1, self.reset_add_page)
        if index != old:
            if self.floating_pet():
                # home page moves this far during the slide (for the cat to land on it)
                shift = start - index * self.page_width if index == HOME else 0
                self.desk_pet.page_changed(old == HOME, index == HOME, index - old, shift)
            else:
                self.desk_pet.run(index - old)
            self.scroll.vertical_position = 0
        target = index * self.page_width
        if animate and (index != old or abs(start - target) > 1):
            # Draw everything the slide will uncover before it starts moving, so the
            # first frames don't stutter while the incoming page is drawn.
            for i in range(min(old, index), max(old, index) + 1):
                warm_up(self.scrolls[i])
            warm_up(self.nav.canvas)
            pause_warming(True)
            self.slide_task = asyncio.ensure_future(self.slide(start, target))
        else:
            self.stop_slide()  # no animation: just show the page
            self.play_streak()

    # 換頁的滑動動畫：把軌道從舊頁的位置推到新頁的位置。
    SLIDE_TIME = 0.3  # s
    MAX_STEP = 1 / 30  # s: the most one frame may advance the slide
    RUN_TIME = 0.75  # s for the bottom cat's run between pages (the GIF's own pace is 0.96 s)

    async def slide(self, start_offset, end_offset):
        loop = asyncio.get_running_loop()
        # Windows wakes sleeping code only every ~15.6 ms by default, so frames came at 16
        # or 31 ms at random (judder). Ask for 1 ms timer resolution just while sliding.
        winmm = getattr(getattr(__import__("ctypes"), "windll", None), "winmm", None)
        if winmm is not None:
            winmm.timeBeginPeriod(1)
        try:
            # Count time frame by frame, at most MAX_STEP per frame: if one frame is slow
            # (a page drawn for the first time), the slide carries on from where it was
            # instead of jumping ahead -- or straight to the end, skipping the animation.
            elapsed, last = 0.0, loop.time()
            while (k := elapsed / self.SLIDE_TIME) < 1:
                eased = (1 - math.cos(math.pi * k)) / 2  # ease-in-out: no jolt at the start
                self.offset = start_offset + (end_offset - start_offset) * eased
                self.place_track(self.offset)
                await asyncio.sleep(1 / 120)
                now = loop.time()
                elapsed += min(now - last, self.MAX_STEP)
                last = now
        finally:
            if winmm is not None:
                winmm.timeEndPeriod(1)
        self.slide_task = None
        self.stop_slide()
        self.play_streak()

    def stop_slide(self, snap=True):
        """End a running slide right away and (snap=True) put the track on the current page."""
        task, self.slide_task = getattr(self, "slide_task", None), None
        if task is not None:
            task.cancel()
        pause_warming(False)
        if snap and hasattr(self, "pager"):
            self.offset = self.page * self.page_width
            self.place_track(self.offset)

    def track_mover(self):
        """move(offset) shows the track pushed left by `offset` px.

        On Windows the native panel holding the track is moved directly: it's just a
        window position change, no layout and no scroll bar. Toga resets the panel
        whenever it re-lays the pager out, so that hook puts it back in place.
        """
        impl = self.pager._impl
        panel = getattr(impl, "native_content", None)
        if panel is not None and hasattr(panel, "Location"):  # Windows (WinForms)
            from System.Drawing import Point

            def move(offset):
                if impl.native.AutoScroll:
                    impl.native.AutoScroll = False  # no horizontal scroll bar
                x = -impl.scale_in(offset)
                if panel.Location.X != x or panel.Location.Y != 0:
                    panel.Location = Point(x, 0)
                    panel.Update()  # paint what just slid into view now, not frames later

            def keep_place():
                # Toga's own ScrollContainer.refreshed() expects a horizontal scroll bar
                # (the track is wider than the window): it shrinks the pages' height by
                # the bar, lays all five pages out again, then restores the height -- so
                # every resize laid every page out two or three times, and the pages lost
                # ~17 px at the bottom. There is no scroll bar here (AutoScroll is off and
                # the panel is moved by hand), so just size the panel and put it back.
                layout = self.pager.content.layout
                impl.apply_layout(layout.width, 0)  # full track width, window height
                move(self.offset)

            impl.refreshed = keep_place
            from System.Windows.Forms import Cursor

            Drawn.page_dragger = PageDragger(self, lambda: impl.scale_out(Cursor.Position.X))
            return move

        if macos.supported(self):  # the mouse and the trackpad both move the pages
            return macos.install_paging(self, PageDragger)

        # Other platforms: the pager is a real horizontal scroll area a finger can drag.
        # Android gets proper paging from its touch events; elsewhere, snap to a page once
        # scrolling settles.
        self.free_scroll = True
        Drawn.page_dragger = None
        if ios.supported(self):
            self.pager.on_scroll = self.on_pager_drift
            return ios.install_paging(self)
        if self.install_touch_paging():
            self.pager.on_scroll = self.on_pager_drift
        else:
            self.pager.on_scroll = self.on_pager_scroll

        def move(offset):
            self.pager.horizontal_position = offset
        return move

    def current_offset(self):
        """Where the track is now (on touch screens the finger may have moved it)."""
        if getattr(self, "free_scroll", False):
            return self.pager.horizontal_position
        return self.offset

    SNAP_DELAY = 0.25  # s without scrolling before the pages snap into place
    SNAP_SHARE = 0.25  # drag this much of a page width to go to the next / previous page

    def on_pager_scroll(self, widget, **kwargs):
        if getattr(self, "slide_task", None) is None:  # our own slides scroll it too
            self.debounce("snap", self.SNAP_DELAY, self.snap_to_page)

    def snap_to_page(self):
        """Touch screens: finish a drag between pages as a proper page change."""
        if getattr(self, "slide_task", None) is not None or not self.page_width:
            return
        moved = self.pager.horizontal_position / self.page_width - self.page  # in pages
        if abs(moved) < 0.01:
            return  # already in place (e.g. the scroll event from our own snap)
        if moved > self.SNAP_SHARE:
            index = self.page + max(1, round(moved))
        elif moved < -self.SNAP_SHARE:
            index = self.page + min(-1, round(moved))
        else:
            index = self.page  # small drag: slide back
        self.show_page(max(0, min(len(self.pages) - 1, index)))

    FLING = 250  # logical px/s: letting go at least this fast turns the page that way
    TURN_SHARE = 0.1  # ...or dragging this much of a page width (like a phone's home screen)

    def settle_pages(self, velocity, start_page):
        """A drag between pages ended: glide to a page, like a phone's home screen.

        velocity: px/s of the finger / pointer when let go (+ = moving right, i.e.
        towards the previous page). A flick turns one page in its direction; otherwise
        even a short drag (TURN_SHARE of a page) turns to the page it was dragged towards.
        """
        if not self.page_width:
            return
        moved = self.current_offset() / self.page_width - start_page  # in pages, + = next
        if velocity <= -self.FLING:
            index = start_page + max(1, round(moved))
        elif velocity >= self.FLING:
            index = start_page + min(-1, round(moved))
        elif moved >= self.TURN_SHARE:
            index = start_page + max(1, round(moved))
        elif moved <= -self.TURN_SHARE:
            index = start_page + min(-1, round(moved))
        else:
            index = start_page  # barely moved: slide back
        self.show_page(max(0, min(len(self.pages) - 1, index)))

    def begin_page_drag(self):
        self.drag_from = self.current_offset()
        self.drag_start_page = self.page
        self.stop_slide(snap=False)
        for i in (self.page - 1, self.page + 1):  # the neighbours slide into view
            if 0 <= i < len(self.scrolls):
                warm_up(self.scrolls[i])

    def drag_pages(self, dx):
        """Move the pages with the pointer (dx px since the press); stiff past the ends."""
        last = (len(self.pages) - 1) * self.page_width
        offset = self.drag_from - dx
        if offset < 0:
            offset /= 3
        elif offset > last:
            offset = last + (offset - last) / 3
        self.offset = offset
        self.place_track(offset)

    def install_touch_paging(self):
        """Android: the pages follow the finger natively; when it lifts, settle on a page
        (by flick speed) instead of letting the scroll view coast and stop anywhere."""
        impl = self.pager._impl
        hsv = getattr(impl, "hScrollView", None)
        if hsv is None:
            return False
        from android.view import MotionEvent, VelocityTracker, View
        from java import dynamic_proxy

        app = self

        class PagerTouch(dynamic_proxy(View.OnTouchListener)):
            def __init__(self):
                super().__init__()
                self.tracker, self.start_page = None, 0

            def onTouch(self, view, event):
                action = event.getActionMasked()
                # A swipe that starts on a card / canvas never shows us its DOWN: the
                # scroll view only takes the touch over (intercepts) once the finger has
                # moved sideways. So start tracking on whichever event comes first.
                app.finger_down = action not in (MotionEvent.ACTION_UP,
                                                 MotionEvent.ACTION_CANCEL)
                if action == MotionEvent.ACTION_DOWN or self.tracker is None:
                    if self.tracker is not None:
                        self.tracker.recycle()
                    self.tracker = VelocityTracker.obtain()
                    self.start_page = app.page
                    app.stop_slide(snap=False)  # catch the pages mid-slide
                if self.tracker is not None:
                    self.tracker.addMovement(event)
                if action not in (MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL):
                    view.onTouchEvent(event)  # the pages follow the finger
                    return True
                # Finger lifted: end the native drag as a *cancel*, so the scroll view
                # doesn't start its own fling (that coasting is what stopped between pages)
                ended = MotionEvent.obtain(event)
                ended.setAction(MotionEvent.ACTION_CANCEL)
                view.onTouchEvent(ended)
                ended.recycle()
                velocity = 0.0
                if self.tracker is not None:
                    self.tracker.computeCurrentVelocity(1000)
                    velocity = impl.scale_out(self.tracker.getXVelocity())
                    self.tracker.recycle()
                    self.tracker = None
                app.settle_pages(velocity, self.start_page)
                return True

        self._pager_touch = PagerTouch()  # keep a reference: Java only holds a weak one
        hsv.setOnTouchListener(self._pager_touch)
        return True

    def on_pager_drift(self, widget, **kwargs):
        """Android: the pages moved sideways. Fine during a swipe or our own slide; any
        other move is Android scrolling a focused text box into view (e.g. the 新增
        page's input after the editor closed), so put the current page back."""
        if getattr(self, "slide_task", None) is None and not getattr(self, "finger_down", False):
            self.debounce("drift", 0.12, self.fix_drift)

    def fix_drift(self):
        if (getattr(self, "slide_task", None) is None and not getattr(self, "finger_down", False)
                and abs(self.pager.horizontal_position - self.page * self.page_width) > 1):
            self.stop_slide()  # snap back onto the page we are on

    def hide_keyboard(self):
        """Android: close the on-screen keyboard and drop the text focus, so Android
        doesn't move it to (and scroll over to) a text box on another page."""
        if ios.supported(self):
            ios.hide_keyboard(self)
            return
        try:
            import toga as _toga
            from android.content import Context

            activity = _toga.App.app._impl.native
            view = activity.getCurrentFocus()
            if view is None:
                return
            imm = activity.getSystemService(Context.INPUT_METHOD_SERVICE)
            imm.hideSoftInputFromWindow(view.getWindowToken(), 0)
            view.clearFocus()
        except ImportError:
            pass  # not Android

    # ------------------------------------------------------------ 使用教學

    def show_tutorial(self):
        """Show the tutorial in place of the app (first launch, or from the settings)."""
        if getattr(self, "tutorial", None) is not None:
            return
        self.tutorial = Tutorial(self.t, self.store.settings["pet"], self.close_tutorial)
        # mouse drags / swipes turn the tutorial's cards, not the (hidden) pages
        self._saved_dragger, Drawn.page_dragger = Drawn.page_dragger, None
        if self.floating_pet():
            self.desk_pet.set_shown(False)
        self.main_window.content = self.tutorial.box

    def close_tutorial(self):
        self.tutorial = None
        self.store.settings["tutorial_done"] = True
        self.store.save()
        Drawn.page_dragger = getattr(self, "_saved_dragger", None)
        self.main_window.content = self.root_box
        if self.floating_pet():
            self.desk_pet.set_shown(self.page != HOME)
        self.loop.call_soon(lambda: (self.fit_pages(force=True),
                                     self.show_page(self.page, animate=False),
                                     self.reanchor_pet(), self.repaint_pages()))

    # ------------------------------------------------------------ 換頁

    def swipe_page(self, step):
        """左滑 (step=+1) 到下一頁、右滑 (step=-1) 到上一頁；寵物跟著跑過去。"""
        if getattr(self, "tutorial", None) is not None:
            self.tutorial.go(step)  # swiping through the tutorial's cards
            return
        if (getattr(self, "settings_open", False) or getattr(self, "login", None) is not None
                or getattr(self, "gift_flow", None) is not None):
            return
        index = self.page + step
        if 0 <= index < len(self.pages):
            self.show_page(index)

    @batched  # one layout pass per page, not one per added / removed widget
    def refresh(self):
        self.refresh_home()
        self.refresh_schedule()
        self.refresh_add()
        self.refresh_mood()

    # ------------------------------------------------------------ 主頁

    def build_home(self):
        s = self.store.settings
        page = self.page_box()
        page.style.gap = 10
        self.date_pill = Pill(self.t, fmt_header(self.today), height=50, size=17, min_size=9)
        self.date_pill.canvas.style.flex = 1
        self.streak_badge = StreakBadge(self.t)
        gear = IconCircle(self.t, "icons/settings.png", 50, lambda w: self.open_settings())
        header = toga.Box(children=[self.streak_badge.canvas, self.date_pill.canvas, gear.canvas],
                          style=Pack(direction=ROW, gap=12, background_color=self.t["bg"]))
        # tap the pet to pet it (no 摸摸 button any more; design: home.png)
        self.pet_view = PetView(self.t, s["pet"], "", on_pet=self.on_pat)
        # 今天的固定行程（上課、考試…）排在上面，往下捲是今天要做的任務
        self.home_fixed_list = self.column(gap=8)
        self.home_list = self.column(gap=8)
        self.home_cards = []
        # 今日行程 only on days with fixed events (the design shows just 今日任務)
        self.home_fixed_section = self.column(gap=8)
        self.home_fixed_heading = Heading(self.t, "今日行程")
        page.add(header, self.pet_view.canvas, self.home_fixed_section,
                 Heading(self.t, "今日任務").canvas, self.home_list)
        return page

    def today_items(self):
        return items_on(self.store.tasks, self.today)

    @batched  # one layout pass per page, not one per added / removed widget
    def refresh_home(self, rebuild_cards=True):
        # tasks changed (or the day did): refresh the phone's reminder texts, a moment later
        if getattr(self, "loop", None) is not None and getattr(self, "_impl", None) is not None:
            self.debounce("notify", 1.0, self.update_notifications)
            if getattr(self, "friends_page", None) is not None:
                self.debounce("social", 3.0, self.friends_page.schedule_push)
        self._refresh_home(rebuild_cards)

    def _refresh_home(self, rebuild_cards=True):
        items = self.today_items()
        flex = [x for x in items if x.kind == "flex"]
        done = sum(x.done for x in flex)
        self.date_pill.set_text(fmt_header(self.today))
        self.refresh_streak()
        msg = self.store.pet_message
        if msg.get("day") == self.today.isoformat() and msg.get("text"):
            line = msg["text"]
        else:
            line = pet.status(self.species, len(flex), done, self.mood)
        all_done = bool(items) and all(x.is_done(self.today) for x in items)
        state = "complete" if all_done else (
            "sleepy" if self.mood == "tired" else "normal"
        )
        self.home_pet_message, self.home_pet_state = line, state
        self.pet_view.show(line, state)

        if not rebuild_cards:
            for card in self.home_cards:
                card.redraw()
            return

        self.home_fixed_list.clear()
        self.home_list.clear()
        self.home_cards = []
        fixed = [x for x in items if x.kind == "fixed"]  # items_on already sorts by time
        # (taken out of the page rather than hidden: a hidden canvas stayed drawn on Windows)
        self.home_fixed_section.clear()
        if fixed:
            self.home_fixed_section.add(self.home_fixed_heading.canvas, self.home_fixed_list)
        for box, tasks, empty in ((self.home_fixed_list, fixed, None),
                                  (self.home_list, flex, "今天沒有任務，好好休息 ☕")):
            if not tasks and empty:
                box.add(self.label(empty, 12, color=self.t["sub"], align=CENTER, margin_top=4))
            for task in tasks:
                card = TaskCard(self.t, task, subtitle(task, self.today),
                                on_check=self.on_home_toggle, on_open=self.open_editor,
                                day=self.today)
                self.home_cards.append(card)
                box.add(card.canvas)

    streak_due = False  # a +1 whose animation waits until 主頁 is showing

    def refresh_streak(self):
        """The flame at the top left: 連續天數 (see streak.py)."""
        data, tasks = self.store.streak, self.store.tasks
        streak.settle(data, tasks, self.today)
        if data.get("day") == self.today.isoformat():
            if self.streak_badge.animation_task is not None:
                return  # the animation ends with the new number
            if self.streak_due:
                self.streak_badge.set_status(data["before"][0], False)
                return
        self.streak_badge.set_status(data.get("count", 0), streak.lit(data, tasks, self.today))

    def play_streak(self):
        """Light the flame for today's +1, once 主頁 is showing."""
        if self.streak_due and self.page == HOME and getattr(self, "slide_task", None) is None:
            self.streak_due = False
            self.streak_badge.animate_checkin(self.store.streak["count"])

    async def watch_day(self):
        """The app stays open past midnight (Windows' tray): show the new day."""
        shown = self.today
        while True:
            await asyncio.sleep(20)
            if self.today != shown:
                shown = self.today
                try:
                    self.refresh_home()
                except Exception:  # try again tomorrow
                    traceback.print_exc()

    def on_pat(self):
        self.store.affection += 1
        self.store.save()
        self.pet_view.pet(
            pet.pat_line(self.species), self.home_pet_message, self.home_pet_state
        )

    def on_toggle(self, task, day=None):
        self.toggle_task(task, day)

    def on_home_toggle(self, task):
        self.toggle_task(task, self.today)

    def mark_task(self, task, day=None, credit_day=None):
        """Check a task or event off (or un-check it): the data only.
        day: the date it was tapped on (weekly events have a check mark for each).
        credit_day: the day whose streak a finished task counts for (today)."""
        done = not task.is_done(day)
        if task.kind == "flex":
            data, credit_day = self.store.streak, credit_day or self.today
            if not done:
                if streak.take_back(data, credit_day, task.id):
                    self.streak_due = False
                    if getattr(self, "streak_badge", None) is not None:  # (stop its animation)
                        self.streak_badge.set_status(data["count"], False)
            elif streak.credit(data, self.store.tasks, credit_day, task.id):
                self.streak_due = credit_day == self.today
        task.set_done(done, day)
        if done:
            self.store.affection += 1
            items = self.today_items()
            is_todays = task in items and (not task.weekly or day == self.today)
            if is_todays and all(x.is_done(self.today) for x in items):
                self.store.pet_message = {
                    "day": self.today.isoformat(),
                    "text": f"今天的任務全部完成！\n{pet.sound(self.species)}"
                            f"～你超棒！",
                }

    def toggle_task(self, task, day=None, credit_day=None):
        self.mark_task(task, day, credit_day)
        self.store.save()
        self.refresh_home(rebuild_cards=False)
        self.play_streak()
        if self.schedule_tab == 0:
            if task.kind == "flex" and not task.day:
                self.refresh_week_unscheduled()
            for block in self.day_blocks:
                block.redraw()
        else:
            self.month_view.redraw()
            for card in self.agenda_cards:
                card.redraw()

    # ------------------------------------------------------------ 行程

    def build_schedule(self):
        page = self.page_box()
        seg = Segmented(self.t, ["週計劃", "月計劃"], self.schedule_tab, self.on_schedule_tab)
        self.schedule_body = self.column(gap=10)
        page.add(seg.canvas, self.schedule_body)

        # 週計劃
        self.week_header = ArrowHeader(self.t, "", lambda: self.shift_week(-1),
                                       lambda: self.shift_week(1))
        self.week_days = self.column(gap=4)
        self.day_blocks = []
        self.week_unscheduled = self.column(gap=8)
        self.unscheduled_cards = []
        replan = Pill(self.t, "請 AI 重新排程 ✨", height=48, size=14, width=230,
                      bg=self.t["accent"], fg=self.t["accent_text"],
                      on_press=lambda w: asyncio.ensure_future(self.on_replan()))
        week_status = self.label("", 11, color=self.t["sub"], align=CENTER)
        self.status_labels.append(week_status)
        self.week_box = self.column(gap=10)
        week_progress = AIProgress(self.t)
        self.ai_progress_views.append(week_progress)
        self.week_box.add(self.week_header.canvas, self.week_days, self.week_unscheduled,
                          self.centered(replan.canvas), week_progress.canvas, week_status)

        # 月計劃
        # tapping a day (or one of its chips) shows that day under the calendar
        self.month_view = MonthView(self.t, lambda: self.store.tasks, self.on_month_select)
        self.month_header = ArrowHeader(self.t, self.month_view.title,
                                        lambda: self.shift_month(-1), lambda: self.shift_month(1))
        self.agenda = self.column(gap=6)
        self.agenda_cards = []
        self.month_box = self.column(gap=10)
        self.month_box.add(self.month_header.canvas, self.month_view.canvas, self.agenda)
        return page

    def on_schedule_tab(self, index):
        if self.editing_in(SCHEDULE):  # switching tabs leaves the editor (unsaved)
            self.editing, self.editor_host = None, ADD
        self.schedule_tab = index
        self.refresh_schedule()
        self.scroll.vertical_position = 0

    def shift_week(self, step):
        self.week_start += timedelta(weeks=step)
        self.refresh_week()

    def shift_month(self, step):
        self.month_view.shift(step)
        self.month_header.set_text(self.month_view.title)

    @batched  # one layout pass per page, not one per added / removed widget
    def refresh_schedule(self):
        if self.editing_in(SCHEDULE):
            return  # the editor is showing here; rebuilt when it closes
        self.schedule_body.clear()
        if self.schedule_tab == 0:
            self.schedule_body.add(self.week_box)
            self.refresh_week()
        else:
            self.schedule_body.add(self.month_box)
            self.month_view.redraw()
            self.refresh_agenda()

    @batched  # one layout pass per page, not one per added / removed widget
    def refresh_week(self):
        end = self.week_start + timedelta(days=6)
        self.week_header.set_text(
            f"{self.week_start.month}/{self.week_start.day} – {end.month}/{end.day}"
        )
        self.week_days.clear()
        self.day_blocks = []
        for i in range(7):
            day = self.week_start + timedelta(days=i)
            block = DayBlock(self.t, day, self.store.tasks, self.on_toggle, self.open_editor,
                             last=i == 6, on_add=lambda d: self.open_editor(None, day=d))
            self.day_blocks.append(block)
            self.week_days.add(block.canvas)

        self.refresh_week_unscheduled()

    def refresh_week_unscheduled(self):
        self.week_unscheduled.clear()
        self.unscheduled_cards = []
        unscheduled = [x for x in self.store.tasks if x.kind == "flex" and not x.done and not x.day]
        if unscheduled:
            self.week_unscheduled.add(
                self.label(f"⏳ 還沒排進去的（{len(unscheduled)}）", 13, bold=True, margin_top=10)
            )
            for task in unscheduled:
                card = TaskCard(self.t, task, subtitle(task, self.today),
                                on_check=self.on_toggle, on_open=self.open_editor)
                self.unscheduled_cards.append(card)
                self.week_unscheduled.add(card.canvas)

    def on_month_select(self, day):
        self.refresh_agenda()
        # bring the day into view (on a phone it's below the calendar); after the layout
        self.loop.call_later(0.05, self.reveal, self.agenda)

    def reveal(self, widget, room=160, page=SCHEDULE):
        """Scroll `page` so the top of `widget` (and `room` px of it) shows."""
        scroll = self.scrolls[page]
        try:
            top = widget.layout.absolute_content_top - scroll.content.layout.absolute_content_top
            seen = scroll.layout.content_height
            now = scroll.vertical_position
            if top + room > now + seen or top < now:
                scroll.vertical_position = max(0, min(top - 8, scroll.max_vertical_position))
        except Exception:
            pass  # not laid out yet: leave the scroll alone

    @batched  # one layout pass per page, not one per added / removed widget
    def refresh_agenda(self):
        """The selected day of the 月計劃, shown like a day of the 週計劃 (all its items)."""
        day = self.month_view.selected
        self.agenda.clear()
        block = DayBlock(self.t, day, self.store.tasks, self.on_toggle, self.open_editor,
                         last=True, on_add=lambda d: self.open_editor(None, day=d), detail=True)
        self.agenda_cards = [block]
        self.agenda.add(block.canvas)

    # ------------------------------------------------------------ 新增

    def build_add(self):
        page = self.page_box()
        self.dump_input = toga.MultilineTextInput(
            placeholder=DUMP_PLACEHOLDER, style=self.input_style(height=200)
        )
        ios.show_whole_placeholder(self.dump_input, self.text_room())
        go = Pill(self.t, "AI 整理並排程 ✨", height=50, size=15, width=240,
                  bg=self.t["accent"], fg=self.t["accent_text"],
                  on_press=lambda w: asyncio.ensure_future(self.on_dump()))
        add_status = self.label("", 11, color=self.t["sub"], align=CENTER)
        self.status_labels.append(add_status)
        add_progress = AIProgress(self.t)
        self.ai_progress_views.append(add_progress)
        self.add_body = self.column(gap=8)
        page.add(
            Pill(self.t, "新增行程", height=56, size=20).canvas,
            self.dump_input,
            self.mic_block(self.dump_input, self.t["accent"]),
            self.centered(go.canvas),
            add_progress.canvas,
            add_status,
            self.add_body,
        )
        return page

    def reset_add_page(self):
        """After leaving 新增: if it shows finished results (a confirmed AI plan, a saved
        task), put it back to its starting form. An unconfirmed AI draft or an open
        editor is unfinished work and stays; so does text typed but not sent yet."""
        if self.page == ADD or self.pending_plan is not None or self.editing_in(ADD):
            return
        if not (self.last_new or self.plan_warnings):
            return  # already blank
        self.last_new, self.plan_warnings = [], []
        self.refresh_add()
        self.scrolls[ADD].vertical_position = 0

    def add_page_state(self):
        """Everything the 新增 page's results list shows (to skip needless rebuilds)."""
        shown = [x for x in self.store.tasks if x.id in self.last_new]
        try:
            return repr((self.pending_plan, self.pending_existing_tasks,
                         sorted(self.pending_existing_ids), self.last_new, shown,
                         [(t.id, r) for t, r in getattr(self, "pending_deletions", [])],
                         sorted(getattr(self, "pending_delete_ids", ())),
                         self.plan_warnings, self.today))
        except Exception:
            return None  # can't tell: always rebuild

    @batched  # one layout pass per page, not one per added / removed widget
    def refresh_add(self, force=True):
        if self.editing_in(ADD):
            return
        state = self.add_page_state()
        if not force and state is not None and state == getattr(self, "_add_state", None):
            return
        self._add_state = state
        self.add_body.clear()
        is_pending = self.pending_plan is not None
        if is_pending:
            results = self.pending_plan.new_tasks
        else:
            by_id = {x.id: x for x in self.store.tasks}
            results = [by_id[i] for i in self.last_new if i in by_id]
        if is_pending or results:  # no "AI 整理結果" heading over nothing
            heading = "AI 整理草稿（尚未加入行程）" if is_pending else "AI 整理結果"
            self.add_body.add(self.label(heading, 13, color=self.t["sub"], align=CENTER,
                                         margin_top=6))
        if is_pending and not results:
            self.add_body.add(self.label("這次沒有新增任務，AI 的其他建議列在下方",
                                         11, color=self.t["sub"], align=CENTER))
        for task in results:
            sub = subtitle(task, self.today)
            if task.kind == "flex":
                sub = (f"排在 {fmt_day(task.day)} {task.time or ''} · " if task.day
                       else "還沒排進去 · ") + (task.note or f"{task.minutes} 分鐘")
            elif task.day:
                sub = f"{fmt_day(task.day)} {task.time or ''} · {task.note}".strip(" ·")
            self.add_body.add(TaskCard(self.t, task, sub, on_check=self.open_editor,
                                       on_open=self.open_editor, mode="edit").canvas)
        if is_pending:
            originals = {task.id: task for task in self.pending_original_tasks}
            updates = [
                task for task in self.pending_existing_tasks
                if task.id in self.pending_existing_ids and task.id in originals
            ]
            if updates:
                self.add_body.add(self.label("AI 建議調整的既有任務", 12, bold=True))
                for task in updates:
                    self.add_body.add(TaskCard(
                        self.t, task, subtitle(task, self.today), on_check=self.open_editor,
                        on_open=self.open_editor, mode="edit",
                    ).canvas)
        if is_pending and self.pending_deletions:
            self.add_body.add(self.label("AI 建議刪除的行程", 12, bold=True))
            self.add_body.add(self.label("確認後才會刪除；不想刪的，把開關關掉就會保留", 10,
                                         color=self.t["sub"]))
            for task, reason in self.pending_deletions:
                self.add_body.add(self.deletion_row(task, reason))
        for w in self.plan_warnings:
            self.add_body.add(self.label(f"⚠ {w}", 11, color="#C0392B"))
        if is_pending:
            self.add_body.add(toga.Box(
                children=[
                    toga.Button("確認並加入行程", on_press=self.confirm_pending_plan),
                    toga.Button("取消草稿", on_press=self.cancel_pending_plan),
                ],
                style=Pack(direction=ROW, gap=8, margin_top=8),
            ))
        if not is_pending:
            # the other way to add something: one item by hand, no AI (a labelled button,
            # not a bare "+", so it's clear what it does)
            manual = Pill(self.t, "＋ 自己新增一個任務 / 行程", height=48, size=14, width=290,
                          on_press=lambda w: self.open_editor(None))
            self.add_body.add(
                self.label("—— 或 ——", 11, color=self.t["sub"], align=CENTER, margin_top=12),
                self.centered(manual.canvas),
                self.label("不用 AI：自己填標題、日期和時間，馬上加進行程", 10,
                           color=self.t["sub"], align=CENTER),
            )

    def deletion_row(self, task, reason):
        """One suggested deletion in the draft: what, when, why, and a 刪除 switch."""
        t = self.t
        when = ""
        if task.day and task.weekly:
            weekday = WEEKDAY_CN[date.fromisoformat(task.day).weekday()]
            when = f"每週{weekday} {task.time or ''}".strip() + "（以後每週的都會一起刪）"
        elif task.day:
            when = f"{fmt_day(task.day)} {task.time or ''}".strip()
        lines = f"「{task.title}」" + (f"  {when}" if when else "") + (
            f"\n原因：{reason}" if reason else "")

        def toggle(widget):
            if widget.value:
                self.pending_delete_ids.add(task.id)
            else:
                self.pending_delete_ids.discard(task.id)

        switch = toga.Switch("刪除這項", value=task.id in self.pending_delete_ids,
                             on_change=toggle,
                             style=Pack(color=t["title"], background_color=t["card"]))
        label = toga.Label("", style=Pack(font_size=12, color=t["title"],
                                          background_color=t["card"]))
        self.set_text(label, lines, 12, indent=32)
        return toga.Box(children=[label, switch],
                        style=Pack(direction=COLUMN, gap=6, margin=(10, 16),
                                   background_color=t["card"]))

    async def on_dump(self):
        if self.pending_plan is not None:
            await self.main_window.dialog(toga.InfoDialog(
                "還有未確認草稿", "請先確認加入或取消目前草稿，再整理新的內容。"
            ))
            return
        text = self.dump_input.value.strip()
        if not text:
            await self.main_window.dialog(
                toga.InfoDialog("還沒有內容", "先把腦袋裡的事打進框框（或按麥克風用說的）")
            )
            return
        plan = await self.run_ai(text, defer=True)
        if plan is None:
            return
        if not plan.new_tasks and not self.pending_existing_ids and not plan.deletions:
            # nothing to add or move: no empty draft; give the text back to rephrase
            self.pending_plan = None
            self.pending_existing_tasks, self.pending_original_tasks = [], []
            self.pending_deletions, self.pending_delete_ids = [], set()
            self.plan_warnings = plan.warnings
            self.dump_input.value = text
            self.status("AI 沒有從這段內容找到要新增的任務，換個說法再試試")
            self.refresh()
            return
        self.pending_dump = text
        self.dump_input.value = ""
        self.plan_warnings = plan.warnings
        self.refresh_add()

    async def on_replan(self):
        plan = await self.run_ai("")
        if plan and plan.warnings:
            await self.main_window.dialog(
                toga.InfoDialog("AI 排程完成", "\n".join(f"⚠ {w}" for w in plan.warnings))
            )

    async def run_ai(self, dump, defer=False):
        """Ask Claude to parse `dump` (may be empty) and (re)schedule everything."""
        if self.busy:
            return None
        if self.pending_plan is not None and not defer:
            await self.main_window.dialog(toga.InfoDialog(
                "還有未確認草稿", "請先確認加入或取消目前草稿，再重新排程。"
            ))
            return None
        self.busy = True
        self.status("")  # the progress card says what's happening
        self.pet_view.show("讓我想想喔……", "normal")
        settings, mood, today, now = dict(self.store.settings), self.mood, self.today, datetime.now()
        original_tasks = copy.deepcopy(self.store.tasks) if defer else None
        tasks = copy.deepcopy(self.store.tasks) if defer else list(self.store.tasks)
        loop = asyncio.get_running_loop()
        self.start_ai_progress()

        def progress(stage, arg=None):  # called on the request's background thread
            loop.call_soon_threadsafe(self.ai_progress_step, stage, arg)

        try:
            data = await loop.run_in_executor(
                None, lambda: make_plan(dump, tasks, settings, today, now, mood, progress)
            )
        except PlanError as e:
            self.stop_ai_progress()
            self.status("")
            self.refresh_home()
            await self.main_window.dialog(toga.ErrorDialog("AI 排程失敗", str(e)))
            return None
        finally:
            self.busy = False
        self.finish_ai_progress()
        if defer:
            plan = apply_plan(data, tasks, today)
            self.pending_plan = plan
            self.pending_existing_tasks = tasks
            self.pending_original_tasks = original_tasks
            originals = {task.id: task for task in original_tasks}
            self.pending_existing_ids = {
                task.id for task in tasks
                if task.id in originals
                and (task.day, task.time) != (originals[task.id].day, originals[task.id].time)
            }
            self.pending_deletions = plan.deletions
            self.pending_delete_ids = {task.id for task, _ in plan.deletions}
            self.plan_warnings = plan.warnings
            if plan.unscheduled:
                plan.warnings.append(
                    f"有 {len(plan.unscheduled)} 件事這兩週排不下，在「行程」頁最下面"
                )
            self.status("草稿已整理，確認後才會加入行程")
            self.refresh()
            return plan

        plan = apply_plan(data, self.store.tasks, today)
        # (no draft to confirm here, so plan.deletions are ignored: the AI only deletes
        # what the user confirms in a 新增 draft)
        self.store.tasks.extend(plan.new_tasks)
        if plan.pet_message:
            self.store.pet_message = {"day": today.isoformat(), "text": plan.pet_message}
        if plan.unscheduled:
            plan.warnings.append(f"有 {len(plan.unscheduled)} 件事這兩週排不下，在「行程」頁最下面")
        self.store.save()
        self.status(f"✨ 排好了（{now:%H:%M}）")
        self.refresh()
        return plan

    # ---- AI progress cards

    def start_ai_progress(self):
        now = asyncio.get_running_loop().time()
        for view in getattr(self, "ai_progress_views", []):
            view.start(now)
        self.ai_progress_step("prepare")

        async def ticker():  # keep the bar moving while Claude thinks
            while self.busy:
                now = asyncio.get_running_loop().time()
                for view in getattr(self, "ai_progress_views", []):
                    if view.canvas.window is not None:
                        view.tick(now)
                await asyncio.sleep(0.1)
        asyncio.get_running_loop().create_task(ticker())

    def ai_progress_step(self, stage, arg=None):
        """A stage reported by the AI request (see ai._post)."""
        if stage == "prepare":
            step = (0, "整理你的內容…")
        elif stage == "connecting":
            step = (1, "連線到 Claude…")
        elif stage == "retry":
            step = (1, f"連線不太穩，重試第 {arg} 次…")
        elif stage == "thinking":
            step = (2, "AI 正在想怎麼排…")
        elif stage == "writing":
            found = (arg or "").count('"title"')  # one per task it has written so far
            step = (3, f"已整理出 {found} 件事…" if found else "開始寫出排程…")
        else:
            return
        for view in getattr(self, "ai_progress_views", []):
            view.step(*step)

    def finish_ai_progress(self):
        for view in getattr(self, "ai_progress_views", []):
            view.step(len(view.STEPS) - 1, "完成！")
            view.fraction = 1.0
            view.redraw()
        asyncio.get_running_loop().call_later(1.2, self.stop_ai_progress)

    def stop_ai_progress(self):
        if self.busy:
            return  # a new run started meanwhile
        for view in getattr(self, "ai_progress_views", []):
            view.stop()

    def confirm_pending_plan(self, widget=None):
        if self.pending_plan is None:
            return
        originals = {task.id: task for task in self.pending_original_tasks}
        updates = {task.id: task for task in self.pending_existing_tasks}
        current = {task.id: task for task in self.store.tasks}
        moved = 0
        for task_id, proposal in updates.items():
            if task_id not in self.pending_existing_ids:
                continue
            original = originals.get(task_id)
            existing = current.get(task_id)
            if original is None or existing is None or existing.to_dict() != original.to_dict():
                continue
            if existing.done or existing.pinned or existing.kind != "flex":
                continue
            for field_name in Task.__dataclass_fields__:
                if field_name not in ("id", "done"):
                    setattr(existing, field_name, getattr(proposal, field_name))
            moved += 1
        removed = 0
        for task_id in self.pending_delete_ids:
            if task_id in current:
                self.store.remove(task_id)
                removed += 1
        plan = self.pending_plan
        self.store.tasks.extend(plan.new_tasks)
        if plan.pet_message:
            self.store.pet_message = {"day": self.today.isoformat(), "text": plan.pet_message}
        self.last_new = [task.id for task in plan.new_tasks]
        self.pending_plan = None
        self.pending_existing_tasks = []
        self.pending_original_tasks = []
        self.pending_existing_ids = set()
        self.pending_deletions = []  # [(task, reason)] the AI's draft wants to delete
        self.pending_delete_ids = set()  # of those, the ones still switched on
        self.pending_dump = ""
        self.store.save()
        added = len(plan.new_tasks)
        parts = ([f"已加入 {added} 個任務"] if added else []) + (
            [f"調整了 {moved} 個既有任務的時間"] if moved else []) + (
            [f"刪除了 {removed} 個行程"] if removed else [])
        self.status("、".join(parts) if parts else "沒有需要加入、調整或刪除的項目")
        self.refresh()

    def cancel_pending_plan(self, widget=None):
        if self.pending_plan is None:
            return
        self.pending_plan = None
        self.pending_existing_tasks = []
        self.pending_original_tasks = []
        self.pending_existing_ids = set()
        self.pending_deletions = []  # [(task, reason)] the AI's draft wants to delete
        self.pending_delete_ids = set()  # of those, the ones still switched on
        self.dump_input.value = self.pending_dump
        self.pending_dump = ""
        self.plan_warnings = []
        self.status("草稿已取消，尚未加入行程")
        self.refresh()

    async def on_mic(self, target):
        target.focus()
        if sys.platform == "win32":
            await asyncio.sleep(0.3)
            try:
                press_win_h()
                return
            except Exception:
                pass
        elif macos.supported(self) and macos.start_dictation():
            return
        await self.main_window.dialog(toga.InfoDialog(
            "語音輸入",
            "點一下輸入框，再按鍵盤上的麥克風（手機）\n或 Win+H（Windows）、按兩下 Fn（Mac）就能用說的。",
        ))

    # ------------------------------------------------------------ 編輯任務

    def open_editor(self, task, day=None):
        """Edit a task (or create one when `task` is None) on the 新增 page.

        `day` pre-fills the date of a new task — used by the + on each day of the 週計劃
        and by 「新增這天的行程」 under the 月計劃, so you can plan a day yourself.
        """
        is_new = task is None
        task = task or Task(title="", day=day.isoformat() if day else None)
        self.editing = (task, is_new)
        # go back to where the editor was opened from once it's saved / cancelled
        self.editor_return = self.page if self.page != ADD else None
        t = self.t
        self.ed_title = toga.TextInput(value=task.title, placeholder="要做什麼？",
                                       style=self.input_style())
        self.ed_note = toga.TextInput(value=task.note, placeholder="備註（例：記得帶學生證）",
                                      style=self.input_style())
        self.ed_kind = toga.Selection(
            items=list(KINDS), value=next(k for k, v in KINDS.items() if v == task.kind)
        )
        self.ed_priority = toga.Selection(
            items=list(PRIORITY_CHOICES), value=PRIORITY_LABEL.get(task.priority, "普通")
        )
        self.ed_day = toga.TextInput(value=task.day or "", placeholder="2026-11-20（空白 = 交給 AI）",
                                     style=self.input_style(flex=1))
        self.ed_time = toga.TextInput(value=task.time or "", placeholder="14:30",
                                      style=self.input_style(width=90))
        self.ed_due = toga.TextInput(value=task.due or "", placeholder="期限 2026-11-22（可空白）",
                                     style=self.input_style(flex=1))
        self.ed_due_time = toga.TextInput(value=task.due_time or "", placeholder="23:59",
                                          style=self.input_style(width=90))
        self.ed_minutes = toga.NumberInput(min=5, max=720, step=5, value=task.minutes,
                                           style=Pack(width=110))
        self.ed_weekly = toga.Switch("每週重複（課表）", value=task.weekly,
                                     style=Pack(color=t["heading"], background_color=t["bg"]))
        self.ed_shared = toga.Switch("讓好友看到這個行程（固定行程才會分享；任務不會）",
                                     value=task.shared,
                                     style=Pack(color=t["heading"], background_color=t["bg"]))

        ios.fit_inputs(t, self.ed_shared, "讓好友看到（只分享固定行程）",
                       self.ed_kind, self.ed_priority, self.ed_minutes)

        def row(*children):
            return toga.Box(children=list(children),
                            style=Pack(direction=ROW, gap=8, background_color=t["bg"]))

        form = self.column(gap=8)
        form.add(
            self.label(("新增任務" if not day else f"新增 {fmt_day(day)} 的任務 / 行程")
                       if is_new else "編輯任務", 15, bold=True, margin_top=6),
            *([self.label("「類型」選彈性任務（自己排好的待辦）或固定行程（上課、考試…）", 10,
                          color=t["sub"])] if is_new and day else []),
            self.label("標題", 11, color=t["sub"]), self.ed_title,
            self.label("類型", 11, color=t["sub"]), self.ed_kind,
            self.label("重要程度", 11, color=t["sub"]), self.ed_priority,
            self.label("日期 / 時間", 11, color=t["sub"]), row(self.ed_day, self.ed_time),
            self.label("期限", 11, color=t["sub"]), row(self.ed_due, self.ed_due_time),
            row(self.label("需要幾分鐘", 11, color=t["sub"], margin_top=6), self.ed_minutes),
            self.ed_weekly, self.ed_shared,
            self.label("備註", 11, color=t["sub"]), self.ed_note,
        )
        buttons = row(
            toga.Button("儲存", on_press=lambda w: asyncio.ensure_future(self.save_editor()),
                        style=Pack(flex=1)),
            toga.Button("取消", on_press=self.close_editor, style=Pack(flex=1)),
        )
        form.add(buttons)
        if not is_new and not self._is_pending_existing_task(task):
            form.add(toga.Button("刪除這個項目",
                                 on_press=lambda w: asyncio.ensure_future(self.delete_editing()),
                                 style=Pack(margin_top=6)))
        if self.page == SCHEDULE:
            # Opened from the 週計劃 / 月計劃: edit right here instead of jumping to 新增.
            self.editor_host, self.editor_return = SCHEDULE, None
            self.editor_scroll = self.scrolls[SCHEDULE].vertical_position
            self.schedule_body.clear()
            self.schedule_body.add(form)
            self.scrolls[SCHEDULE].vertical_position = 0
            return
        self.editor_host = ADD
        self.add_body.clear()
        self.add_body.add(form)
        self._add_state = None  # the results list is gone: rebuild it next time
        self.show_page(ADD)
        self.scroll.vertical_position = self.scroll.max_vertical_position

    def close_editor(self, widget=None):
        self.editing = None
        self.finish_editor()

    def editing_in(self, host):
        """Is the task editor open on page `host` (ADD or SCHEDULE)?"""
        return bool(self.editing) and getattr(self, "editor_host", ADD) == host

    def finish_editor(self, refreshed=False):
        """The editor closed (self.editing is None): put its page back as it was.

        refreshed: the app has just rebuilt every page (after a save / delete).
        """
        self.hide_keyboard()
        if getattr(self, "editor_host", ADD) == SCHEDULE:
            self.editor_host = ADD
            if not refreshed:
                self.refresh_schedule()
            back = getattr(self, "editor_scroll", 0)
            scroll = self.scrolls[SCHEDULE]

            def restore():  # once the rebuilt page has been laid out
                scroll.vertical_position = min(back, scroll.max_vertical_position)
            self.loop.call_later(0.05, restore)
            return
        if not refreshed:
            self.refresh_add()
        self.leave_editor()

    def leave_editor(self):
        """Back to the page the editor was opened from (if it wasn't the 新增 page)."""
        back, self.editor_return = getattr(self, "editor_return", None), None
        if back is not None and self.page == ADD:
            self.show_page(back)

    def _is_pending_existing_task(self, task):
        return task.id in self.pending_existing_ids

    def _is_pending_task(self, task):
        if self.pending_plan is None:
            return False
        return (
            task.id in self.pending_existing_ids
            or any(draft.id == task.id for draft in self.pending_plan.new_tasks)
        )

    async def save_editor(self):
        task, is_new = self.editing
        try:
            title = self.ed_title.value.strip()
            if not title:
                raise ValueError("請輸入標題")
            day, time = valid_date(self.ed_day.value), valid_time(self.ed_time.value)
            due, due_time = valid_date(self.ed_due.value), valid_time(self.ed_due_time.value)
            kind = KINDS[self.ed_kind.value]
            if kind == "fixed" and not day:
                raise ValueError("固定行程要填日期")
        except ValueError as e:
            await self.main_window.dialog(toga.ErrorDialog("再檢查一下", str(e)))
            return
        task.title, task.kind, task.note = title, kind, self.ed_note.value.strip()
        task.priority = PRIORITY_CHOICES[self.ed_priority.value]
        task.day, task.time, task.due, task.due_time = day, time, due, due_time
        task.minutes = int(self.ed_minutes.value or 30)
        task.weekly = bool(self.ed_weekly.value) and kind == "fixed"
        task.shared = bool(self.ed_shared.value)
        task.pinned = kind == "flex" and day is not None  # 你自己指定的時間，AI 不會再移動
        if self._is_pending_task(task):
            self.editing = None
            self.finish_editor()
            return
        if is_new:
            self.store.tasks.append(task)
            self.last_new.append(task.id)
        self.store.save()
        self.editing = None
        self.hide_keyboard()  # before the editor's text boxes are removed
        self.refresh()
        self.finish_editor(refreshed=True)
        if task.kind == "flex" and not task.day:
            await self.run_ai("")  # 沒指定時間的新任務：請 AI 找空檔

    async def delete_editing(self):
        task, _ = self.editing
        if await self.main_window.dialog(toga.ConfirmDialog("刪除", f"確定要刪除「{task.title}」嗎？")):
            if self.pending_plan and any(
                draft.id == task.id for draft in self.pending_plan.new_tasks
            ):
                self.pending_plan.new_tasks = [
                    draft for draft in self.pending_plan.new_tasks if draft.id != task.id
                ]
                self.editing = None
                self.finish_editor()
                return
            if self._is_pending_existing_task(task):
                self.editing = None
                self.pending_existing_ids.discard(task.id)
                self.finish_editor()
                return
            self.store.remove(task.id)
            self.store.save()
            self.editing = None
            self.hide_keyboard()
            self.refresh()
            self.finish_editor(refreshed=True)

    # ------------------------------------------------------------ 情緒

    def build_mood(self):
        t = self.t
        page = self.page_box()
        seg = Segmented(t, ["好情緒罐罐", "壞情緒廢紙簍"], self.mood_tab, self.on_mood_tab)
        self.mood_prompt = self.label("", 17, bold=True, margin=(10, 0, 0, 4))
        self.mood_input = toga.MultilineTextInput(placeholder="輸入內容…",
                                                  style=self.input_style(height=200))
        self.mood_button = Pill(t, "", height=48, size=14, width=200, bg=t["accent"],
                                fg=t["accent_text"],
                                on_press=lambda w: asyncio.ensure_future(self.on_mood_submit()))
        self.mood_reply = self.label("", 12, color=t["sub"], align=CENTER)
        # the jar with a marble per good memory / the trash can (animated on submit)
        self.mood_scene = MoodScene(t)
        self.mood_body = self.column(gap=8)
        page.add(seg.canvas, self.mood_prompt, self.mood_input,
                 self.mic_block(self.mood_input, t["accent"]),
                 self.centered(self.mood_button.canvas), self.mood_reply, self.mood_body)
        return page

    def on_mood_tab(self, index):
        self.mood_tab = index
        self.set_text(self.mood_reply, "")
        self.refresh_mood()

    @batched  # one layout pass per page, not one per added / removed widget
    def refresh_mood(self):
        good = self.mood_tab == 0
        self.set_text(self.mood_prompt, "今天發生了什麼有趣的事?" if good else "有什麼不愉快的事情嗎?",
                      17, bold=True, indent=4)
        # (Canvas text can't draw color emoji like 🫙 on Windows, so plain text here)
        self.mood_button.set_text("放進罐罐" if good else "揉一揉丟掉")
        self.mood_body.clear()
        self.mood_body.add(self.mood_scene.canvas)
        self.mood_scene.show("jar" if good else "trash", len(self.store.jar))
        if not good:
            self.mood_body.add(self.label(
                "寫下來、丟掉，就不會一直在腦袋裡轉了。\n這裡的內容不會被儲存。",
                11, color=self.t["sub"], align=CENTER))
            return
        jar = self.store.jar
        self.mood_body.add(self.label(f"罐罐裡有 {len(jar)} 顆好心情", 14, bold=True,
                                      align=CENTER, margin_top=6))
        if jar:
            self.mood_body.add(self.centered(Pill(
                self.t, "抽一顆回憶 ✨", height=44, size=13, width=180, bg=self.t["seg_bg"],
                fg=self.t["seg_text"],
                on_press=lambda w: asyncio.ensure_future(self.draw_memory())).canvas))
        for item in reversed(jar[-5:]):
            box = toga.Box(
                children=[
                    toga.Label(fmt_day(item["day"]), style=Pack(
                        font_size=10, color=self.t["sub"], background_color=self.t["card"])),
                    self.jar_label(item["text"]),
                ],
                style=Pack(direction=COLUMN, gap=4, margin=(10, 16),
                           background_color=self.t["card"]),
            )
            self.mood_body.add(box)

    async def on_mood_submit(self):
        text = self.mood_input.value.strip()
        if not text:
            return
        pet_type = self.species
        self.mood_input.value = ""
        if self.mood_tab == 0:
            self.store.jar.append({"day": self.today.isoformat(), "text": text})
            if self.mood == "tired":
                self.store.moods[self.today.isoformat()] = "normal"
            self.store.save()
            self.set_text(self.mood_reply,
                          f"{self.store.settings['pet_name']}：{pet.emotion_reply(pet_type, True)}")
            self.refresh_mood()
            self.mood_scene.drop_marble()  # a new marble falls into the jar
            self.loop.call_later(0.05, self.reveal, self.mood_scene.canvas, 200, MOOD)
            return
        self.set_text(self.mood_reply,
                      f"{self.store.settings['pet_name']}：{pet.emotion_reply(pet_type, False)}")
        self.mood_scene.throw_paper()  # crumpled up and into the trash can
        self.loop.call_later(0.05, self.reveal, self.mood_scene.canvas, 200, MOOD)
        await asyncio.sleep(MoodScene.THROW_TIME + 0.5)  # let it land before asking
        if self.mood != "tired" and await self.main_window.dialog(toga.QuestionDialog(
            "今天輕鬆一點？", "要不要請 AI 把今天的任務減量，其他的往後挪？"
        )):
            self.store.moods[self.today.isoformat()] = "tired"
            self.store.save()
            await self.run_ai("")

    async def draw_memory(self):
        item = random.choice(self.store.jar)
        await self.main_window.dialog(toga.InfoDialog(f"🫙 {fmt_day(item['day'])}", item["text"]))

    # ------------------------------------------------------------ 設定

    def build_settings(self):
        """設定頁（設計稿第 25、26 頁）。改了就自動儲存；API key 例外，要按它自己的「儲存」。"""
        t, s = self.t, self.store.settings
        page = self.page_box()
        page.style.gap = 10

        def heading(text):
            return self.label(text, 13, color=t["heading"], margin=(10, 0, 0, 14))

        self.set_status = self.label("改了就會自動儲存", 10, color=t["sub"], align=CENTER)
        self.avatar_view = AvatarView(t, self.avatar_image(),
                                      lambda: asyncio.ensure_future(self.on_pick_avatar()))
        pets = assets.available_pets(t.get("dark"))
        pet_picker = PetPicker(t, pets, s["pet"] if s["pet"] in pets else pets[0],
                               lambda v: self.set_setting("pet", v), draw_pet(t, s["pet"]))
        theme_picker = CirclePicker(t, list(themes.THEMES), s["theme"],
                                    lambda v: self.set_setting("theme", v), draw_theme(themes))

        minutes = sorted({60, 90, 120, 150, 180, 240, 300, 360, 480, 600, int(s["day_minutes"])})
        self.set_rows = {
            "max_daily": ChoiceRow(t, "每天最多幾件事", [1, 2, 3, 4, 5], int(s["max_daily"]),
                                   lambda v: self.set_setting("max_daily", v),
                                   lambda v: f"{v} 件"),
            "day_minutes": ChoiceRow(t, "每天可用多少時間", minutes, int(s["day_minutes"]),
                                     lambda v: self.set_setting("day_minutes", v),
                                     lambda v: f"{v} 分鐘"),
            "day_start": ChoiceRow(t, "一天從幾點開始", list(range(0, 24)), int(s["day_start"]),
                                   lambda v: self.set_setting("day_start", v),
                                   lambda v: f"{v}:00"),
            "day_end": ChoiceRow(t, "到幾點結束", list(range(1, 25)), int(s["day_end"]),
                                 lambda v: self.set_setting("day_end", v), lambda v: f"{v}:00"),
        }
        replan = ValueRow(t, "請 AI 照新偏好重新排程 ✨", icon=None, center=True,
                          on_press=lambda: asyncio.ensure_future(self.run_ai("")))
        remind = ToggleRow(t, "每天提醒我看今日任務", s["remind_on"],
                           lambda v: self.set_setting("remind_on", v))
        self.key_status = self.label("", 10, color=t["sub"], margin_left=14)

        page.add(
            self.label("設定", 22, bold=True, align=CENTER, color=t["title"]),
            self.avatar_view.canvas,
            self.editable_row("user_name", "名字", center=True, placeholder="@你的名字"),
            self.set_status,
            heading("我的毛孩"), pet_picker.canvas,
            self.editable_row("pet_name", "寵物名字", center=True, placeholder="幫牠取個名字"),
            heading(f"外觀設定 · {s['theme']}"), theme_picker.canvas,
            heading("行程偏好"), *(row.canvas for row in self.set_rows.values()), replan.canvas,
            heading("提醒設定"), remind.canvas,
            self.editable_row("remind_time", "通知時間", placeholder="21:00"),
            *(
                [self.label("時間到手機會收到通知，App 沒打開也會", 10, color=t["sub"],
                            margin_left=14),
                 ValueRow(t, "傳送測試通知", icon=None, center=True,
                          on_press=self.on_test_notification).canvas]
                if notify.supported() else
                [ToggleRow(t, "任務和行程時間到時通知我", s["notify_tasks"],
                           lambda v: self.set_setting("notify_tasks", v)).canvas,
                 self.label("會跳出 Windows 通知；關掉視窗後，輕日常會留在右下角的系統匣繼續提醒",
                            10, color=t["sub"], margin_left=14),
                 ValueRow(t, "傳送測試通知", icon=None, center=True,
                          on_press=self.on_test_notification).canvas]
                if windows_tray.supported(self) else
                [self.label("（App 開著時會跳出提醒）", 10, color=t["sub"], margin_left=14)]
            ),
            heading("帳號"), *self.account_rows(),
            heading("隱私與資料"),
            self.editable_row("api_key", "Claude API key", password=True, live=False,
                              placeholder="sk-ant-…（空白 = 用 ANTHROPIC_API_KEY）"),
            self.key_status,
            self.label("按「AI 整理」時，你輸入的文字和兩週內的行程\n"
                       "會傳給 Claude API 來排程；情緒罐罐的內容不會傳給 Claude。\n"
                       + ("資料存在這台裝置上，也會備份到你的帳號（好友看得到你的行程）。"
                          if self.account.signed_in else "資料都存在這台裝置上。"),
                       10, color=t["sub"], margin=(0, 14)),
            ValueRow(t, "清除已完成的任務", icon=None, center=True,
                     on_press=lambda: self.on_clear_done(None)).canvas,
            ValueRow(t, "清除全部資料", icon=None, danger=True,
                     on_press=lambda: asyncio.ensure_future(self.on_clear_all())).canvas,
            heading("說明"),
            ValueRow(t, "使用教學", icon=None, center=True, on_press=self.show_tutorial).canvas,
        )
        return page

    def account_rows(self):
        """設定 › 帳號: who is signed in (and 登出), or a 登入 button."""
        t = self.t
        if self.account.signed_in:
            rows = [ValueRow(t, f"已登入：{self.account.name}", icon=None, center=True).canvas,
                    self.label(f"朋友輸入你的帳號名稱「{self.account.name}」就能加你好友。", 11,
                               color=t["sub"], margin=(0, 14))]
            rows.append(self.label("任務、行程和設定會自動備份到雲端（Claude API key 只存在這台裝置）。",
                                   10, color=t["sub"], margin=(0, 14)))
            rows.append(ValueRow(t, "登出", icon=None, danger=True,
                                 on_press=lambda: asyncio.ensure_future(self.on_sign_out())).canvas)
            return rows
        return [
            ValueRow(t, "登入 / 建立新帳號", icon=None, center=True,
                     on_press=lambda: self.show_login()).canvas,
            self.label("還沒登入：任務與行程只存在這台裝置。登入後會備份到雲端，也能加好友。",
                       10, color=t["sub"], margin=(0, 14)),
        ]

    def setting_text(self, key):
        """What a pencil row shows for a setting."""
        value = self.store.settings.get(key, "")
        if key == "api_key":
            return "已設定 ••••" + value[-4:] if value else "未設定（用環境變數）"
        return str(value)

    def editable_row(self, key, label, center=False, password=False, live=True, placeholder=""):
        """A pencil row: tap it to edit inline.

        live=True saves while you type (「完成」 just closes it); live=False (the API key)
        saves only when its own 「儲存」 is pressed.
        """
        t = self.t
        box = toga.Box(style=Pack(direction=COLUMN, background_color=t["bg"]))
        shown = ValueRow(t, self.setting_text(key) if center else label,
                         "" if center else self.setting_text(key), icon="pencil", center=center)
        field_cls = toga.PasswordInput if password else toga.TextInput
        field = field_cls(value=self.store.settings.get(key, ""), placeholder=placeholder,
                          style=self.input_style(flex=1, height=40))
        done = toga.Button("完成" if live else "儲存", style=Pack(width=80, height=40))
        editor = toga.Box(children=[field, done],
                          style=Pack(direction=ROW, gap=8, margin=(4, 14),
                                     background_color=t["bg"]))

        def refresh_label():
            if center:
                shown.label = self.setting_text(key)
                shown.redraw()
            else:
                shown.set_value(self.setting_text(key))

        def open_editor():
            box.clear()
            box.add(editor)
            field.focus()

        def close_editor(*args, **kwargs):
            if not live:
                self.on_save_api_key(field.value)
            refresh_label()
            box.clear()
            box.add(shown.canvas)

        shown.on_tap = open_editor
        done.on_press = close_editor
        if live:
            field.on_change = lambda w: self.set_setting(key, w.value)
        box.add(shown.canvas)
        return box

    @batched  # the status line, linked rows etc. change in one layout pass
    def set_setting(self, key, value):
        """Save one setting as soon as it changes (everything except the API key)."""
        self._set_setting(key, value)
        if key == "user_name" and getattr(self, "friends_page", None) is not None:
            self.debounce("social", 3.0, self.friends_page.schedule_push)
        if key in ("remind_on", "remind_time", "pet_name"):
            if key == "remind_on" and value:
                if notify.IOS:
                    asyncio.ensure_future(self.ios_notifications_allowed())
                else:
                    notify.ask_permission()  # Android 13+: "allow notifications?"
            self.update_notifications()

    def _set_setting(self, key, value):
        s = self.store.settings
        if key in ("pet_name", "user_name"):
            value = value.strip()
            if not value:
                self.show_setting_status("名字不能空白", error=True)
                return
        if key == "remind_time":
            try:
                value = valid_time(value)
            except ValueError:
                value = None
            if not value:
                self.show_setting_status("通知時間請用 21:00 這種格式", error=True)
                return
        if s.get(key) == value:
            return
        s[key] = value
        note = "已儲存 ✓"
        # keep the day's hours sensible: the end must come after the start
        if key == "day_start" and s["day_end"] <= value:
            s["day_end"] = value + 1
            self.set_rows["day_end"].current = s["day_end"]
            self.set_rows["day_end"].set_value(f"{s['day_end']}:00")
            note = "已儲存 ✓ 結束時間也往後調了"
        elif key == "day_end" and value <= s["day_start"]:
            s["day_start"] = value - 1
            self.set_rows["day_start"].current = s["day_start"]
            self.set_rows["day_start"].set_value(f"{s['day_start']}:00")
            note = "已儲存 ✓ 開始時間也往前調了"
        self.store.save()
        if key in ("max_daily", "day_minutes", "day_start", "day_end"):
            note += "  排程偏好改了，可以請 AI 重新排程"
        self.show_setting_status(note)
        if key in ("theme", "pet"):
            # rebuild after this handler returns (it belongs to a widget being replaced)
            self.loop.call_soon(self.rebuild_keep_scroll)
        elif key == "pet_name":
            self.debounce("refresh", 0.6, self.refresh)  # the name shows up on other pages

    def show_setting_status(self, text, error=False):
        self.set_text(self.set_status, text, 10)
        self.set_status.style.color = "#C0392B" if error else self.t["sub"]

    def rebuild_keep_scroll(self):
        """Re-theme everything but stay where you were on the settings page.

        The window doesn't paint while the new UI is built and swapped in and the
        settings page is scrolled back; then it paints once. Before, you saw the old
        content disappear, the new one appear at the top, then jump down (flashing).
        """
        position = self.scroll.vertical_position
        with frozen_window(self.main_window):
            self.build_ui()
            self.show_setting_status("已儲存 ✓")
            self.scroll.vertical_position = min(position, self.scroll.max_vertical_position)
        # (once more after the layout has fully settled, in case it wasn't final yet)
        self.loop.call_soon(lambda: setattr(self.scroll, "vertical_position",
                                            min(position, self.scroll.max_vertical_position)))

    def debounce(self, name, delay, callback):
        """Run `callback` once, `delay` s after the last call with this `name`."""
        handles = self.__dict__.setdefault("_debounce", {})
        if name in handles:
            handles[name].cancel()
        handles[name] = self.loop.call_later(delay, callback)

    def on_save_api_key(self, key):
        key = (key or "").strip()
        self.store.settings["api_key"] = key
        self.store.save()
        self.set_text(self.key_status, "API key 已儲存 ✓" if key
                      else "已清除，改用環境變數 ANTHROPIC_API_KEY", 10, indent=14)

    def avatar_image(self):
        if getattr(self, "_avatar", None) is not None:
            return self._avatar
        path = self.store.settings.get("avatar") or ""
        if path and not Path(path).exists():  # iOS moves the app's folder at every update
            path = Path(self.paths.data) / Path(path).name
        if path and Path(path).exists():
            try:
                return toga.Image(src=Path(path).read_bytes())
            except Exception:  # not a picture toga can open
                return None
        return None

    async def on_pick_avatar(self):
        """Pick a picture for the round avatar at the top of the settings page: it is
        cut into a round icon, kept on this device and (signed in) put in the profile,
        where friends see it and other devices get it."""
        try:
            data = await avatar.pick_picture(self)
            if not data:
                return
            png = await self.loop.run_in_executor(None, avatar.round_icon, data)
            self.save_avatar(png)
        except Exception as e:
            await self.main_window.dialog(toga.ErrorDialog("換不了大頭貼", str(e)))
            return
        self.show_setting_status("大頭貼換好了 ✓")
        if self.account.signed_in:
            try:
                user_id = self.account.session["user_id"]
                await self.account.run(
                    lambda: social.update_profile(user_id, avatar=avatar.to_text(png)))
                self.friends_page.me = dict(self.friends_page.me or {},
                                            avatar=avatar.to_text(png))
            except social.SocialError as e:
                self.show_setting_status(f"大頭貼存在這台裝置了，但上傳失敗：{e}", error=True)

    def save_avatar(self, png):
        """Keep a round icon (PNG bytes) as this device's avatar and show it."""
        dest = Path(self.paths.data) / "avatar.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(png)
        self.store.settings["avatar"] = str(dest)
        self.store.save()
        image = toga.Image(src=png)  # (not the path: toga caches images by path)
        self._avatar = image
        if getattr(self, "avatar_view", None) is not None:
            self.avatar_view.image = image
            self.avatar_view.redraw()

    def on_clear_done(self, widget):
        # (a weekly event goes on: checking off one week doesn't finish it)
        self.store.tasks = [x for x in self.store.tasks if x.weekly or not x.done]
        self.store.save()
        self.refresh()

    async def on_clear_all(self):
        if await self.main_window.dialog(toga.ConfirmDialog(
            "清除全部", "確定要刪除所有任務和好情緒罐罐嗎？設定和寵物好感度會保留。"
        )):
            self.store.tasks, self.store.jar, self.last_new = [], [], []
            self.store.pet_message = {}
            self.store.save()
            self.refresh()

    # ------------------------------------------------------------ 提醒

    def reminder_body(self, day):
        """The reminder text for `day`: what's still to do (and the fixed events)."""
        left = [x for x in items_on(self.store.tasks, day) if not x.done or x.kind == "fixed"]
        if not left:
            return "今天的事都做完了，好好休息！"
        return f"今天有 {len(left)} 件事：\n" + "\n".join(
            f"• {x.time} {x.title}" if x.time else f"• {x.title}" for x in left)

    def update_notifications(self):
        """Phone: hand the reminder time and the coming days' texts to the notification
        alarm (it fires even when the app is closed). Desktop: nothing to do."""
        self.update_widgets()
        if not notify.supported():
            return
        try:
            bodies = {d: self.reminder_body(d) for d in notify.upcoming_days(self.today)}
            notify.update(self.store.settings, bodies,
                          f"{self.store.settings['pet_name']} 提醒你")
        except Exception:
            traceback.print_exc()

    async def ios_notifications_allowed(self):
        """iOS: ask to notify (once; later it's a switch in the phone's settings)."""
        if await notify.allowed():
            return True
        self.show_setting_status("通知被關掉了：請到 iPhone 的「設定」→「通知」"
                                 "→「buff_ur_life」打開", error=True)
        return False

    async def test_ios_notification(self):
        if await self.ios_notifications_allowed():
            notify.test()
            self.show_setting_status("已送出測試通知 ✓")

    def on_test_notification(self):
        if self.tray is not None:
            self.tray.notify(*self.daily_reminder(self.today))
            self.show_setting_status("已送出測試通知 ✓")
            return
        if notify.IOS:
            self.update_notifications()
            asyncio.ensure_future(self.test_ios_notification())
            return
        if not notify.has_permission():
            notify.ask_permission()
            self.show_setting_status("請先允許「輕日常」傳送通知，再按一次", error=True)
            return
        self.update_notifications()
        notify.test()
        self.show_setting_status("已送出測試通知，看看手機的通知欄 ✓")

    def daily_reminder(self, day):
        return (f"{self.store.settings['pet_name']} 提醒你 · 週{WEEKDAY_CN[day.weekday()]}",
                self.reminder_body(day))

    REMIND_LATE = timedelta(minutes=30)  # after sleep: older reminders are let go

    def due_notifications(self, since, now):
        """Windows: the notifications [(title, text)] for (since, now]."""
        s, since = self.store.settings, max(since, now - self.REMIND_LATE)
        out = []
        due = due_between(self.store.tasks, since, now) if s["notify_tasks"] else []
        if len(due) == 1:
            t = due[0]
            what = "行程時間到了" if t.kind == "fixed" else f"該開始了 · {t.minutes} 分鐘"
            out.append((t.title, f"{t.time} {what}" + (f"\n{t.note}" if t.note else "")))
        elif due:  # one notification: a second would replace the first
            out.append((f"{len(due)} 件事的時間到了",
                        "\n".join(f"{t.time} {t.title}" for t in due)))
        if s["remind_on"]:
            at = datetime.strptime(s["remind_time"], "%H:%M").time()
            for day in {since.date(), now.date()}:
                if since < datetime.combine(day, at) <= now:
                    out.append(self.daily_reminder(day))
        return out

    async def windows_reminders(self):
        since = datetime.now()
        while True:
            await asyncio.sleep(5)
            now = datetime.now()
            try:
                for title, text in self.due_notifications(since, now):
                    self.tray.notify(title, text)
                    await asyncio.sleep(7)  # let one be seen before the next replaces it
            except Exception:  # never let one bad reminder end the loop
                traceback.print_exc()
            since = now

    async def reminder_loop(self):
        """Windows: notifications from the tray. Other desktops: a reminder dialog at the
        set time while the app is open. (On the phone the notification does this, even
        with the app closed.)"""
        if self.tray is not None:
            await self.windows_reminders()
        while True:
            await asyncio.sleep(20)
            if notify.supported():
                continue
            s = self.store.settings
            now = datetime.now()
            if not s["remind_on"] or now.strftime("%H:%M") != s["remind_time"]:
                continue
            if self.reminded == now.date():
                continue
            self.reminded = now.date()
            await self.main_window.dialog(toga.InfoDialog(*self.daily_reminder(now.date())))


def main():
    return BuffUrLife()
