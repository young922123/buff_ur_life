"""送牛奶 / 小卡片 (設計稿 choose.png、card.png).

Tap the milk on a friend's bar:

* 送一杯熱牛奶給好友吧！ — 「直接送熱牛奶」 sends a milk at once; 「附上一張小卡片」 opens:
* 寫一張小卡片 — ◀ ▶ pick the card (blue / green / purple), write up to 100 characters
  below (shown on the card above as you type), 「送出卡片」.

Gifts go into the Supabase table `gifts` (social.send_gift). Receiving is a temporary
pop-up for now (app.check_gifts) -- the real design comes later.
"""

import asyncio

import toga
from toga.style.pack import COLUMN, ROW, Pack

from . import assets, social
from .widgets import Drawn, Pill, draw_fitted, font

CARD_COLORS = ["blue", "green", "purple"]
CARD_NAMES = {"blue": "藍色", "green": "綠色", "purple": "紫色"}
MAX_CARD = 100
# the white writing area inside the card pictures (fractions of the picture)
CARD_INSIDE = (0.06, 0.11, 0.94, 0.89)
TITLE_BG = "#E3E0CF"


class Picture(Drawn):
    def __init__(self, t, name, height, width=None):
        super().__init__(t, height=height, width=width)
        self.name = name

    def paint(self, p, w, h):
        img = assets.image(self.name)
        if img is not None:
            draw_fitted(p, img, 0, 0, w, h)


class TitleBanner(Drawn):
    """The beige brush-stroke banner with a title (送一杯熱牛奶給好友吧！)."""

    def __init__(self, t, text):
        super().__init__(t, height=64)
        self.text = text

    def paint(self, p, w, h):
        p.rect(w * 0.06, 6, w * 0.88, h - 12, TITLE_BG, 22)
        f = font(19, bold=True)
        p.text(p.fit(self.text, w * 0.8, f), w / 2, h / 2, "#555555", f, center=True)


class OptionCard(Drawn):
    """A rounded grey box: a label on top and a picture under it (直接送熱牛奶…)."""

    def __init__(self, t, label, picture, on_press):
        super().__init__(t, height=190, on_press=on_press)
        self.label, self.picture = label, picture

    def paint(self, p, w, h):
        p.rect(0, 0, w, h, "#EAEAEA", 24)
        f = font(14)
        p.text(p.fit(self.label, w - 16, f), w / 2, 32, "#555555", f, center=True)
        img = assets.image(self.picture)
        if img is not None:
            draw_fitted(p, img, w * 0.2, 56, w * 0.6, h - 72)


class CardPreview(Drawn):
    """The chosen card with ◀ ▶ beside it and what's being written, drawn on it."""

    ARROW = 26

    def __init__(self, t, color, on_change):
        super().__init__(t, height=220)
        self.color, self.text, self.on_change = color, "", on_change
        self.card_box = (0, 0, 0, 0)

    def paint(self, p, w, h):
        a = self.ARROW
        cw = w - 2 * (a + 12)
        img = assets.image(f"gifts/card_{self.color}.png")
        if img is not None:
            iw, ih = img.size
            s = min(cw / iw, h / ih)
            dw, dh = iw * s, ih * s
            x, y = (w - dw) / 2, (h - dh) / 2
            p.c.draw_image(img, x, y, dw, dh)
            self.card_box = (x, y, dw, dh)
            l, t_, r, b = CARD_INSIDE
            tx, ty = x + l * dw + 10, y + t_ * dh + 8
            room_w, room_h = (r - l) * dw - 20, (b - t_) * dh * 0.72  # (the cat's corner)
            f = font(13)
            lines = p.wrap(self.text, room_w, f, max(1, int(room_h // 20)))
            for i, line in enumerate(lines):
                p.text(line, tx, ty + 10 + i * 20, "#333333", f)
        grey = "#D9D9D9"
        for cx, direction in ((a / 2 + 4, -1), (w - a / 2 - 4, 1)):
            tip, back = cx + direction * a / 2, cx - direction * a / 2
            p.polygon([(tip, h / 2), (back, h / 2 - a * 0.6), (back, h / 2 + a * 0.6)], grey)

    def press(self, x, y):
        w, _ = self.size
        if x < self.ARROW + 16:
            self.on_change(-1)
        elif x > w - self.ARROW - 16:
            self.on_change(1)

    def set(self, color=None, text=None):
        if color is not None:
            self.color = color
        if text is not None:
            self.text = text
        self.redraw()


class GiftFlow:
    """The two screens for sending to `friend` (a profile dict); on_close() leaves."""

    def __init__(self, app, friend, on_close):
        self.app, self.friend, self.on_close = app, friend, on_close
        self.t = app.t
        self.color = CARD_COLORS[0]
        self.box = toga.Box(style=Pack(direction=COLUMN, flex=1, background_color=self.t["bg"]))
        self.show_choose()

    @property
    def friend_name(self):
        return self.friend.get("name") or self.friend.get("username") or "好友"

    def screen(self, back, *widgets):
        """A screen: 「‹ 返回」 on top, then the widgets in the app's column."""
        t = self.t
        self.box.clear()
        back_pill = Pill(t, "‹ 返回", height=40, size=14, width=96, bold=False,
                         on_press=lambda w: back())
        column = toga.Box(children=[back_pill.canvas, *widgets],
                          style=Pack(direction=COLUMN, gap=18, width=self.app.column_width() - 44,
                                     margin=(14, 22, 0, 22), background_color=t["bg"]))
        row = self.app.centered(column)
        row.style.flex = 1
        self.box.add(row)

    # ---- 送一杯熱牛奶給好友吧！

    def show_choose(self):
        t = self.t
        options = toga.Box(children=[
            OptionCard(t, "直接送熱牛奶", "gifts/milk.png",
                       lambda w: asyncio.ensure_future(self.send_milk())).canvas,
            OptionCard(t, "附上一張小卡片", "gifts/milk_flowers.png",
                       lambda w: self.show_card()).canvas,
        ], style=Pack(direction=ROW, gap=14, background_color=t["bg"]))
        for card in options.children:
            card.style.flex = 1
        self.screen(self.on_close, TitleBanner(t, "送一杯熱牛奶給好友吧！").canvas,
                    Picture(t, "gifts/cat_with_milk.png", 230).canvas, options)

    async def send_milk(self):
        if await self.send("milk"):
            await self.app.main_window.dialog(toga.InfoDialog(
                "送出熱牛奶", f"已經送一杯熱牛奶給「{self.friend_name}」了！"))
            self.on_close()

    # ---- 寫一張小卡片

    def show_card(self):
        t, app = self.t, self.app
        self.preview = CardPreview(t, self.color, self.change_color)
        self.text_input = toga.MultilineTextInput(
            placeholder="今天辛苦了!", on_change=self.typed,
            style=app.input_style(height=90))
        form_bg = "#F2F1EF"  # the grey box around the writing (labels share its colour)
        to = toga.Label(f"給{self.friend_name}：",
                        style=Pack(font_size=13, color="#555555", background_color=form_bg))
        self.count = toga.Label(f"最多{MAX_CARD}字",
                                style=Pack(font_size=10, color="#9A9A9A", background_color=form_bg))
        form = toga.Box(children=[to, self.text_input, self.count],
                        style=Pack(direction=COLUMN, gap=10, margin=(14, 18, 14, 18),
                                   background_color=form_bg))
        send = Pill(t, "送出卡片", height=48, size=16, width=260, bold=False,
                    on_press=lambda w: asyncio.ensure_future(self.send_card()))
        self.screen(self.show_choose, TitleBanner(t, "寫一張小卡片").canvas, self.preview.canvas,
                    form, app.centered(send.canvas))

    def change_color(self, step):
        i = (CARD_COLORS.index(self.color) + step) % len(CARD_COLORS)
        self.color = CARD_COLORS[i]
        self.preview.set(color=self.color)

    def typed(self, widget):
        text = widget.value or ""
        if len(text) > MAX_CARD:
            widget.value = text = text[:MAX_CARD]
        self.preview.set(text=text)
        self.count.text = f"{len(text)} / {MAX_CARD} 字"

    async def send_card(self):
        text = (self.text_input.value or "").strip()
        if not text:
            await self.app.main_window.dialog(toga.InfoDialog("小卡片", "先在卡片上寫點什麼吧！"))
            return
        if await self.send("card", color=self.color, message=text[:MAX_CARD]):
            await self.app.main_window.dialog(toga.InfoDialog(
                "送出卡片", f"熱牛奶和{CARD_NAMES[self.color]}小卡片送給「{self.friend_name}」了！"))
            self.on_close()

    async def send(self, kind, color=None, message=None):
        account = self.app.account
        if not account.signed_in:
            await self.app.main_window.dialog(toga.InfoDialog("送牛奶", "登入後才能送禮物給好友。"))
            return False
        user_id = account.session["user_id"]
        try:
            await asyncio.get_running_loop().run_in_executor(None, lambda: social.send_gift(
                user_id, self.friend["id"], kind, color, message))
        except social.SocialError as e:
            await self.app.main_window.dialog(toga.ErrorDialog("送不出去", str(e)))
            return False
        return True


def received_text(gift):
    """TEMP receiving: the pop-up for one received gift -> (title, text)."""
    sender = gift.get("sender") or {}
    who = sender.get("name") or sender.get("username") or "好友"
    if gift.get("kind") == "card":
        color = CARD_NAMES.get(gift.get("card_color"), "")
        return "收到小卡片", f"「{who}」送你一杯熱牛奶和一張{color}小卡片：\n\n{gift.get('message') or ''}"
    return "收到熱牛奶", f"「{who}」送你一杯熱牛奶！"
