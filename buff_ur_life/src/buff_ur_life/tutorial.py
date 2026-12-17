"""使用教學：第一次打開 App 時出現，之後可以從「設定 › 使用教學」再看一次。

A few cards, one per part of the app: a picture, a title and what you can do there.
上一步 / 下一步 (or swipe), 略過 to close; the last card's button starts the app.
"""

import toga
from toga.style.pack import COLUMN, ROW, Pack

from . import assets
from .widgets import Drawn, Pill, draw_fitted, font

STEPS = [
    ("pet", "歡迎來到輕日常",  # (no emoji: canvas fonts can't draw them)
     "把腦袋裡亂糟糟的事丟進來，AI 會幫你整理成任務，排進接下來兩週，"
     "還會留時間給你休息。你的毛孩會陪你一起完成每一天。\n\n"
     "左右滑動或按下面的按鈕看下一頁。"),
    ("icons/home.png", "主頁：今天要做什麼",
     "上面是今天的固定行程（上課、考試…），往下捲是今天的任務。\n"
     "點任務右邊的圓圈就完成了，做完全部毛孩會幫你慶祝！\n"
     "按「摸摸」可以跟毛孩互動。"),
    ("icons/edit.png", "新增：交給 AI 整理",
     "在「新增」頁把想到的事情打進框框，或按麥克風用說的，"
     "再按「AI 整理並排程」。\n"
     "AI 會先給你一份草稿，按「確認並加入行程」才會真的加進去。\n"
     "說「明天社團取消了」，AI 也會建議幫你刪掉那個行程。\n"
     "只想加一件事？用「＋ 自己新增一個任務 / 行程」。"),
    ("icons/schedule.png", "行程：週計劃與月計劃",
     "「週計劃」一天一個區塊；「月計劃」點某一天，下面就會列出那天的全部行程和任務。\n"
     "按每天右上角的 ＋ 自己加事情，點任何一項就能修改或刪除。\n"
     "在各頁之間可以左右滑動切換。"),
    ("icons/mood.png", "情緒：好的收藏、壞的丟掉",
     "開心的事放進「好情緒罐罐」，想看的時候再打開回味。\n"
     "不愉快的事寫進「壞情緒廢紙簍」丟掉，讓毛孩安慰你。\n"
     "這些內容只存在你的手機上，不會傳給 AI。"),
    ("icons/friends.png", "好友：一起安排時間",
     "按 ＋ 輸入朋友的帳號名稱加好友；朋友輸入你的帳號名稱也能加你。\n"
     "點自己的那一條可以留言，朋友的留言會顯示在他們那一條上。\n"
     "「行事曆」點上面朋友的圓圈，就能把他們的行程和你的疊在一起看，"
     "再按「尋找共同空檔」找大家都有空的時間。"),
    ("icons/settings.png", "設定：照你的步調",
     "設定在主頁右上角的齒輪。\n"
     "選你的毛孩和主題顏色，設定每天最多幾件事、一天從幾點到幾點。\n"
     "打開「每天提醒我看今日任務」，時間到手機會收到通知。\n"
     "使用 AI 前，要先在「隱私與資料」貼上 Claude API key。\n"
     "想再看一次教學，在設定最下面按「使用教學」。"),
]


class TutorialCard(Drawn):
    """One step: picture, title, explanation, and the step dots."""

    def __init__(self, t, pet_name):
        super().__init__(t, height=470, on_press=None)
        self.pet_name = pet_name
        self.index = 0

    def paint(self, p, w, h):
        t = self.t
        picture, title, body = STEPS[self.index]
        p.rect(0, 0, w, h, t["card"], 22)
        if picture == "pet":
            img = assets.pet_image(self.pet_name, "happy", t.get("dark"))[1]
        else:
            img = assets.image(picture)
        if img is not None:
            draw_fitted(p, img, w / 2 - 70, 26, 140, 140)
        p.text(p.fit(title, w - 32, font(19, True)), w / 2, 196, t["title"], font(19, True),
               center=True)
        y, left = 236, 28  # the explanation reads left-aligned, inside the card's margin
        for line in p.wrap(body, w - 2 * left, font(13), 10):
            p.text(line, left, y, t["title"], font(13))
            y += 22
        n, gap = len(STEPS), 16
        x0 = w / 2 - (n - 1) * gap / 2
        for i in range(n):
            if i == self.index:
                p.circle(x0 + i * gap, h - 22, 5, t["accent"])
            else:
                p.circle(x0 + i * gap, h - 22, 3.5, t["line"])


class Tutorial:
    """The tutorial screen; on_done() is called when it is closed."""

    def __init__(self, t, pet_name, on_done):
        self.t, self.on_done = t, on_done
        self.card = TutorialCard(t, pet_name)
        self.back = Pill(t, "上一步", height=48, size=14, width=120,
                         on_press=lambda w: self.go(-1))
        self.next = Pill(t, "下一步", height=48, size=14, width=160, bg=t["accent"],
                         fg=t["accent_text"], on_press=lambda w: self.go(1))
        skip = Pill(t, "略過", height=34, size=12, bold=False, width=80,
                    on_press=lambda w: self.on_done())
        bg = t["bg"]
        inner = toga.Box(
            children=[
                toga.Box(children=[toga.Box(style=Pack(flex=1, background_color=bg)),
                                   skip.canvas],
                         style=Pack(direction=ROW, background_color=bg)),
                self.card.canvas,
                toga.Box(children=[self.back.canvas,
                                   toga.Box(style=Pack(flex=1, background_color=bg)),
                                   self.next.canvas],
                         style=Pack(direction=ROW, background_color=bg)),
            ],
            style=Pack(direction=COLUMN, gap=16, margin=(24, 24, 24, 24), background_color=bg),
        )
        # an outer box so the margin around the card has the theme background too
        self.box = toga.Box(children=[inner],
                            style=Pack(direction=COLUMN, flex=1, background_color=bg))
        self.show(0)

    def go(self, step):
        """step +1 / -1: next / previous card (past the last one: done)."""
        index = self.card.index + step
        if index >= len(STEPS):
            self.on_done()
        elif index >= 0:
            self.show(index)

    def show(self, index):
        self.card.index = index
        self.card.redraw()
        last = index == len(STEPS) - 1
        self.next.set_text("開始使用" if last else "下一步")
        self.back.canvas.style.visibility = "hidden" if index == 0 else "visible"
