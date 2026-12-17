"""登入 / 建立新帳號 screens (設計稿「登入畫面」「建立新帳號」).

Shown in place of the app: at the first start (until the user signs in or presses
略過) and from 設定 › 帳號 ›「登入」. on_done(signed_in) is called when the user leaves.
"""

import asyncio

import toga
from toga.style.pack import COLUMN, ROW, Pack

from . import assets, social
from .widgets import Drawn, draw_fitted, font

WHITE, INK, GREY = "#FFFFFF", "#1A1A1A", "#A9A9A4"


class Picture(Drawn):
    """A resources/ picture, fitted into its box, on white."""

    def __init__(self, name, height, width=None):
        super().__init__({"bg": WHITE}, height=height, width=width)
        self.name = name

    def paint(self, p, w, h):
        img = assets.image(self.name)
        if img is not None:
            draw_fitted(p, img, 0, 0, w, h)


class TextLink(Drawn):
    """Grey text you can tap (建立新帳號, 忘記密碼, 略過)."""

    def __init__(self, text, on_press, size=15, underline_chars=0, height=34, color=GREY):
        super().__init__({"bg": WHITE}, height=height, on_press=on_press)
        # (not self.size: Drawn keeps the canvas's (width, height) there)
        self.text, self.font_size = text, size
        self.underline_chars, self.color = underline_chars, color

    def paint(self, p, w, h):
        f = font(self.font_size, bold=True)
        p.text(p.fit(self.text, w, f), 0, h / 2, self.color, f)
        if self.underline_chars:  # 略過 is underlined in the design
            uw = p.width(self.text[: self.underline_chars], f)
            y = h / 2 + self.font_size * 0.8
            p.line(0, y, uw, y, self.color, 1.5)


class BoxButton(Drawn):
    """The boxed 登入 / 建立 button of the design."""

    def __init__(self, text, on_press, width=86, height=46):
        super().__init__({"bg": WHITE}, height=height, width=width, on_press=on_press)
        self.text, self.busy = text, False

    def set_busy(self, busy):
        self.busy = busy
        self.redraw()

    def paint(self, p, w, h):
        p.rect(1, 1, w - 2, h - 2, "#F2F2F0" if self.busy else WHITE)
        p.outline(1, 1, w - 2, h - 2, INK, 0, 1.4)
        text = "…" if self.busy else self.text
        p.text(text, w / 2, h / 2, GREY if self.busy else INK, font(17, bold=True), center=True)

    def press(self, x, y):
        if not self.busy and self.on_press:
            self.on_press(self)


class TitleLines(Drawn):
    """——— 建立新帳號 ———"""

    def __init__(self, text):
        super().__init__({"bg": WHITE}, height=56)
        self.text = text

    def paint(self, p, w, h):
        f = font(22, bold=True)
        tw = p.width(self.text, f)
        p.text(self.text, w / 2, h / 2, INK, f, center=True)
        gap = 18
        p.line(0, h / 2, w / 2 - tw / 2 - gap, h / 2, INK, 1.2)
        p.line(w / 2 + tw / 2 + gap, h / 2, w, h / 2, INK, 1.2)


class LoginScreen:
    def __init__(self, app, on_done, mode="login"):
        self.app, self.on_done = app, on_done
        self.box = toga.Box(style=Pack(direction=COLUMN, flex=1, background_color=WHITE))
        self.show(mode)

    # ---- pieces

    def field(self, label, secret=False, placeholder=""):
        cls = toga.PasswordInput if secret else toga.TextInput
        entry = cls(placeholder=placeholder,
                    style=Pack(flex=1, font_size=14, background_color=WHITE, color=INK))
        name = toga.Label(label, style=Pack(width=64, font_size=17, font_weight="bold",
                                            color=INK, background_color=WHITE))
        row = toga.Box(children=[name, entry],
                       style=Pack(direction=ROW, gap=8, background_color=WHITE))
        return row, entry

    def note(self, text="", color=GREY, size=11):
        label = toga.Label("", style=Pack(font_size=size, color=color, background_color=WHITE))
        self.app.set_text(label, text, size, indent=40)
        return label

    def spacer(self, height=None, flex=None):
        style = dict(background_color=WHITE)
        if height:
            style["height"] = height
        if flex:
            style["flex"] = flex
        return toga.Box(style=Pack(**style))

    def column(self):
        width = self.app.column_width() - 40  # (the margins come on top of the width)
        return toga.Box(style=Pack(direction=COLUMN, gap=12, width=width,
                                   margin=(0, 20, 0, 20), background_color=WHITE))

    def centered(self, widget):
        return toga.Box(children=[self.spacer(flex=1), widget, self.spacer(flex=1)],
                        style=Pack(direction=ROW, flex=1, background_color=WHITE))

    # ---- the two screens

    def show(self, mode):
        self.mode = mode
        self.box.clear()
        column = self.column()
        if mode == "login":
            self.build_login(column)
        else:
            self.build_signup(column)
        self.box.add(self.centered(column))

    def build_login(self, column):
        account_row, self.account = self.field("帳號", placeholder="帳號名稱")
        password_row, self.password = self.field("密碼", secret=True)
        self.button = BoxButton("登入", lambda w: asyncio.ensure_future(self.on_sign_in()))
        links = toga.Box(children=[
            TextLink("建立新帳號", lambda w: self.show("signup")).canvas,
            TextLink("忘記密碼", lambda w: asyncio.ensure_future(self.on_forgot())).canvas,
        ], style=Pack(direction=COLUMN, flex=1, background_color=WHITE))
        actions = toga.Box(children=[links, self.button.canvas],
                           style=Pack(direction=ROW, gap=8, background_color=WHITE))
        self.status = self.note()
        skip = TextLink("略過：您的任務與行程將不會儲存到雲端", lambda w: self.on_skip(),
                        size=13, underline_chars=2)
        column.add(self.spacer(height=40), Picture("logo.png", 190).canvas, self.spacer(height=26),
                   account_row, password_row, actions, self.status, skip.canvas)

    def build_signup(self, column):
        account_row, self.account = self.field("帳號", placeholder="3–30 個英文字母或數字")
        password_row, self.password = self.field("密碼", secret=True,
                                                 placeholder=f"至少 {social.MIN_PASSWORD} 個字")
        self.button = BoxButton("建立", lambda w: asyncio.ensure_future(self.on_sign_up()))
        skip = TextLink("略過", lambda w: self.on_skip(), size=15, underline_chars=2)
        skip.canvas.style.flex = 1  # (in a row a canvas needs a width)
        actions = toga.Box(children=[skip.canvas, self.button.canvas],
                           style=Pack(direction=ROW, background_color=WHITE))
        form = toga.Box(children=[account_row, password_row, actions],
                        style=Pack(direction=COLUMN, gap=12, flex=1, background_color=WHITE))
        cat = Picture(assets.pet_image(assets.DEFAULT_PET, "normal")[0], 150, width=110)
        body = toga.Box(children=[form, cat.canvas],
                        style=Pack(direction=ROW, gap=12, background_color=WHITE))
        self.status = self.note()
        back = TextLink("‹ 已經有帳號了？登入", lambda w: self.show("login"), size=13)
        column.add(self.spacer(height=30), TitleLines("建立新帳號").canvas, self.spacer(height=90),
                   body, self.status, back.canvas)

    # ---- actions

    def say(self, text, error=False):
        self.status.style.color = "#C0392B" if error else GREY
        self.app.set_text(self.status, text, 11, indent=40)

    async def busy(self, action):
        self.button.set_busy(True)
        self.say("")
        try:
            return await action
        except social.SocialError as e:
            self.say(str(e), error=True)
            return None
        finally:
            self.button.set_busy(False)

    async def on_sign_in(self):
        done = await self.busy(self.signed_in(self.app.account.sign_in(
            self.account.value, self.password.value)))
        if done:
            self.on_done(True)

    async def on_sign_up(self):
        result = await self.busy(self.app.account.sign_up(self.account.value,
                                                          self.password.value))
        if result is True:
            self.on_done(True)
        elif result is False:  # an email account: it must be confirmed first
            account = self.account.value
            self.show("login")
            self.account.value = account
            self.say("帳號建立了！請打開寄到信箱的確認信，點連結之後再回來登入。")

    async def signed_in(self, coro):
        await coro
        return True

    async def on_forgot(self):
        if not (self.account.value or "").strip():
            self.say("先在「帳號」填你的電子郵件，再按「忘記密碼」。", error=True)
            return
        if await self.busy(self.signed_in(self.app.account.reset_password(self.account.value))):
            self.say("重設密碼的信寄出了，請到信箱查看。")

    def on_skip(self):
        self.app.store.settings["login_skipped"] = True
        self.app.store.save()
        self.on_done(False)
