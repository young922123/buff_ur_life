"""
輕日常 LightDay — 腦力大掃除、自動排程、情緒調節閥，還有一隻陪你的寵物。
"""

import asyncio
from datetime import date, datetime

import toga
from toga.style.pack import BOLD, CENTER, COLUMN, ROW, Pack

from . import pet
from .brain import parse_dump
from .calendar_view import MonthView, WeekView
from .holidays import holiday_on
from .scheduler import fmt_day, items_on, occurs_on, schedule
from .storage import Store

MOODS = {"😊 有活力": "good", "😐 普通": "normal", "😫 好累": "tired"}
PETS = {"🐱 貓": "cat", "🐶 狗": "dog"}
CATEGORY_ICON = {
    "study": "📚", "health": "🏃", "chore": "🧹", "errand": "🛒",
    "social": "🍽", "class": "🏫", "other": "🧩",
}
DUMP_HINT = (
    "一次把腦袋裡的事全部丟進來，用「、」「，」或換行分開。\n"
    "例：這週要讀微積分第三章、寫通識報告、買洗髮精、運動三次、週三晚上跟朋友吃飯\n"
    "課表：每週一10點到12點離散數學、每週二8:00-10:00普通物理\n"
    "🎤 想用語音：Windows 按 Win+H、手機點鍵盤上的麥克風，就能直接口述。"
)


def column(**style):
    return toga.Box(style=Pack(direction=COLUMN, **style))


class LightDay(toga.App):
    def startup(self):
        self.store = Store(self.paths.data / "lightday.json")
        self.result = None

        self.tabs = toga.OptionContainer(
            content=[
                ("今日", self.build_today()),
                ("月曆", self.build_month()),
                ("週程", self.build_week()),
                ("傾倒", self.build_dump()),
                ("設定", self.build_settings()),
            ],
            style=Pack(flex=1),
        )
        self.main_window = toga.MainWindow(title="輕日常", size=(440, 760))
        self.main_window.content = self.tabs
        self.reschedule()
        self.main_window.show()

    # ---------- helpers ----------

    @property
    def today(self):
        return date.today()

    @property
    def mood(self):
        return self.store.moods.get(self.today.isoformat(), "normal")

    def reschedule(self):
        s = self.store.settings
        self.result = schedule(
            self.store.tasks,
            self.today,
            max_per_day=int(s["max_daily"]),
            day_minutes=int(s["day_minutes"]),
            mood=self.mood,
            now=datetime.now().hour * 60 + datetime.now().minute,
        )
        self.store.save()
        self.refresh()

    def refresh(self):
        self.refresh_today()
        self.refresh_month()
        self.week.draw()

    def today_tasks(self):
        iso = self.today.isoformat()
        fixed = sorted(
            (t for t in self.store.tasks if t.kind == "fixed" and occurs_on(t, self.today)),
            key=lambda t: t.time or "",
        )
        core = [t for t in self.store.tasks if t.kind == "flex" and t.day == iso]
        return fixed, core

    # ---------- 今日 ----------

    def build_today(self):
        self.pet_face = toga.Label("", style=Pack(font_size=56, text_align=CENTER))
        self.pet_name = toga.Label("", style=Pack(text_align=CENTER, font_weight=BOLD))
        self.pet_line = toga.Label("", style=Pack(text_align=CENTER, margin_bottom=4))
        pat = toga.Button("摸摸 🐾", on_press=self.on_pat, style=Pack(margin=(0, 80)))

        self.mood_select = toga.Selection(
            items=list(MOODS),
            value=next(k for k, v in MOODS.items() if v == self.mood),
            on_change=self.on_mood,
            style=Pack(flex=1),
        )
        mood_row = toga.Box(
            children=[toga.Label("今天的狀態：", style=Pack(margin_top=4)), self.mood_select],
            style=Pack(direction=ROW, gap=6),
        )

        self.today_list = column(gap=6)
        box = column(margin=14, gap=8)
        box.add(self.pet_face, self.pet_name, self.pet_line, pat, mood_row, self.today_list)
        return toga.ScrollContainer(content=box, horizontal=False)

    def refresh_today(self):
        fixed, core = self.today_tasks()
        s = self.store.settings
        done = sum(t.done for t in core)
        face, line = pet.status(s["pet_type"], len(core), done, self.mood)
        self.pet_face.text = face
        self.pet_name.text = f"{s['pet_name']}  {pet.hearts(self.store.affection)}"
        self.pet_line.text = line

        self.today_list.clear()
        self.today_list.add(
            toga.Label(f"📅 {fmt_day(self.today)}", style=Pack(font_weight=BOLD, font_size=14))
        )
        if self.today.isoformat() in self.result.light_days:
            self.today_list.add(toga.Label("🌙 今晚有固定行程，今天是輕量日，只排小任務"))
        for t in fixed:
            self.today_list.add(toga.Label(f"📌 {t.time}  {t.title}"))

        self.today_list.add(
            toga.Label(f"今日核心任務（{len(core)}）", style=Pack(font_weight=BOLD, margin_top=8))
        )
        if not core:
            self.today_list.add(toga.Label("沒有任務，好好休息 ☕"))
        for t in core:
            icon = CATEGORY_ICON.get(t.category, "🧩")
            when = f"{t.time} " if t.time else ""
            switch = toga.Switch(f"{when}{icon} {t.title} · {t.minutes} 分", value=t.done)
            switch.on_change = lambda w, task=t: self.on_toggle(task, w.value)
            self.today_list.add(switch)

        for w in self.result.warnings:
            self.today_list.add(toga.Label(w, style=Pack(color="#c0392b", margin_top=4)))

    def on_toggle(self, task, value):
        task.done = value
        if value:
            self.store.affection += 1
        self.store.save()
        self.refresh()

    def on_pat(self, widget):
        self.store.affection += 1
        self.store.save()
        self.pet_name.text = (
            f"{self.store.settings['pet_name']}  {pet.hearts(self.store.affection)}"
        )
        self.pet_line.text = pet.pat_line(self.store.settings["pet_type"])
        self.pet_face.text = pet.face(self.store.settings["pet_type"], "happy")

    def on_mood(self, widget):
        self.store.moods[self.today.isoformat()] = MOODS[widget.value]
        self.reschedule()

    # ---------- 傾倒 ----------

    def build_dump(self):
        self.dump_input = toga.MultilineTextInput(
            placeholder="這週要讀微積分第三章、寫通識報告……", style=Pack(flex=1, height=220)
        )
        self.dump_preview = toga.Label("")
        box = column(margin=14, gap=8)
        box.add(
            toga.Label("🧠 腦力大掃除", style=Pack(font_weight=BOLD, font_size=16)),
            toga.Label(DUMP_HINT),
            self.dump_input,
            toga.Button("丟進去，自動排程 ✨", on_press=self.on_dump),
            self.dump_preview,
        )
        return box

    async def on_dump(self, widget):
        text = self.dump_input.value.strip()
        if not text:
            return
        new = parse_dump(text, self.today)
        self.store.tasks.extend(new)
        self.reschedule()
        self.dump_input.value = ""

        lines = []
        for t in new:
            if t.kind == "fixed":
                lines.append(f"📌 {fmt_day(t.day)} {t.time} {t.title}（固定）")
            elif t.day:
                lines.append(f"{CATEGORY_ICON.get(t.category, '🧩')} {t.title} → {fmt_day(t.day)}")
            else:
                lines.append(f"⏳ {t.title} → 排不下")
        self.dump_preview.text = "\n".join(lines)
        msg = f"收到 {len(new)} 件事，已幫你排好！\n\n" + "\n".join(lines)
        if self.result.warnings:
            msg += "\n\n" + "\n".join(self.result.warnings)
        await self.main_window.dialog(toga.InfoDialog("排程完成", msg))
        self.tabs.current_tab = 0

    def on_empty_slot(self, day, hhmm):
        """週程點空白處：預填日期時間，跳到傾倒頁讓你輸入行程。"""
        self.dump_input.value = f"{day.month}/{day.day} {hhmm} "
        self.tabs.current_tab = 3
        self.dump_input.focus()

    # ---------- 月曆 ----------

    def build_month(self):
        self.month = MonthView(lambda: self.store.tasks, self.on_select_day)
        self.month_title = toga.Label(
            self.month.title, style=Pack(flex=1, font_size=16, font_weight=BOLD, margin_top=4)
        )
        self.agenda = column(margin=(4, 14, 14, 14), gap=2)
        return toga.Box(
            children=[
                self.nav_bar(self.month_title, self.month),
                self.month.canvas,
                toga.ScrollContainer(content=self.agenda, horizontal=False, style=Pack(flex=0.7)),
            ],
            style=Pack(direction=COLUMN),
        )

    def nav_bar(self, title_label, view):
        def move(step):
            view.shift(step)
            title_label.text = view.title

        def today(widget):
            view.go_today()
            title_label.text = view.title
            if view is self.month:
                self.refresh_agenda()

        return toga.Box(
            children=[
                title_label,
                toga.Button("今天", on_press=today),
                toga.Button("◀", on_press=lambda w: move(-1), style=Pack(width=44)),
                toga.Button("▶", on_press=lambda w: move(1), style=Pack(width=44)),
            ],
            style=Pack(direction=ROW, margin=(10, 14, 6, 14), gap=4),
        )

    def on_select_day(self, day):
        self.month_title.text = self.month.title
        self.refresh_agenda()

    def refresh_month(self):
        self.month.draw()
        self.refresh_agenda()

    def refresh_agenda(self):
        day = self.month.selected
        self.agenda.clear()
        title = fmt_day(day)
        if holiday := holiday_on(day):
            title += f"  🎌 {holiday}"
        if day.isoformat() in self.result.light_days:
            title += "  🌙 輕量日"
        self.agenda.add(toga.Label(title, style=Pack(font_weight=BOLD, font_size=13)))
        items = items_on(self.store.tasks, day)
        if not items:
            self.agenda.add(toga.Label("這天沒有行程 ☕"))
        for t in items:
            self.agenda.add(self.task_row(t))
        if self.result.overflow:
            self.agenda.add(
                toga.Label("⏳ 排不下的", style=Pack(font_weight=BOLD, margin_top=10))
            )
            for t in self.result.overflow:
                self.agenda.add(self.task_row(t))

    # ---------- 週程 ----------

    def build_week(self):
        self.week = WeekView(lambda: self.store.tasks, self.on_block, self.on_empty_slot)
        self.week_title = toga.Label(
            self.week.title, style=Pack(flex=1, font_size=16, font_weight=BOLD, margin_top=4)
        )
        return toga.Box(
            children=[
                self.nav_bar(self.week_title, self.week),
                toga.ScrollContainer(
                    content=toga.Box(children=[self.week.canvas], style=Pack(direction=COLUMN)),
                    horizontal=False,
                    style=Pack(flex=1),
                ),
            ],
            style=Pack(direction=COLUMN),
        )

    def on_block(self, task):
        asyncio.ensure_future(self.show_task(task))

    async def show_task(self, t):
        if t.kind == "fixed":
            if t.weekly:
                when = f"每週{'一二三四五六日'[date.fromisoformat(t.day).weekday()]}"
            else:
                when = fmt_day(t.day)
            kind = "固定行程（每週重複）" if t.weekly else "固定行程"
        else:
            when = fmt_day(t.day) if t.day else "未排入"
            kind = "自動排程的任務" + ("（已完成）" if t.done else "")
        msg = f"{kind}\n{when} {t.time or ''} · {t.minutes} 分鐘\n\n要刪除這個項目嗎？"
        if await self.main_window.dialog(toga.ConfirmDialog(t.title, msg)):
            self.on_delete(t.id)

    def task_row(self, t):
        if t.kind == "fixed":
            repeat = " 🔁" if t.weekly else ""
            text = f"📌 {t.time} {t.title}{repeat}"
        else:
            check = "☑" if t.done else "☐"
            when = f"{t.time} " if t.time else ""
            icon = CATEGORY_ICON.get(t.category, "🧩")
            text = f"{check} {when}{icon} {t.title} · {t.minutes} 分"
        delete = toga.Button("✕", on_press=lambda w, tid=t.id: self.on_delete(tid))
        return toga.Box(
            children=[toga.Label(text, style=Pack(flex=1, margin_top=6)), delete],
            style=Pack(direction=ROW, gap=6),
        )

    def on_delete(self, task_id):
        self.store.remove(task_id)
        self.reschedule()

    # ---------- 設定 ----------

    def build_settings(self):
        s = self.store.settings
        self.pet_select = toga.Selection(
            items=list(PETS), value=next(k for k, v in PETS.items() if v == s["pet_type"])
        )
        self.name_input = toga.TextInput(value=s["pet_name"])
        self.max_select = toga.Selection(items=["2", "3"], value=str(s["max_daily"]))
        self.minutes_input = toga.NumberInput(
            min=30, max=720, step=15, value=int(s["day_minutes"])
        )
        box = column(margin=14, gap=8)
        box.add(
            toga.Label("寵物", style=Pack(font_weight=BOLD)),
            self.pet_select,
            toga.Label("寵物名字"),
            self.name_input,
            toga.Label("每天最多幾件核心任務", style=Pack(font_weight=BOLD, margin_top=8)),
            self.max_select,
            toga.Label("每天可用來做事的時間（分鐘）"),
            self.minutes_input,
            toga.Button("儲存設定", on_press=self.on_save_settings),
            toga.Button("清除已完成的任務", on_press=self.on_clear_done, style=Pack(margin_top=16)),
            toga.Button("清除全部資料", on_press=self.on_clear_all),
        )
        return box

    async def on_save_settings(self, widget):
        s = self.store.settings
        s["pet_type"] = PETS[self.pet_select.value]
        s["pet_name"] = self.name_input.value.strip() or "麻糬"
        s["max_daily"] = int(self.max_select.value)
        s["day_minutes"] = int(self.minutes_input.value or 180)
        self.reschedule()
        await self.main_window.dialog(toga.InfoDialog("已儲存", "設定已更新，已重新排程 ✨"))

    def on_clear_done(self, widget):
        self.store.tasks = [t for t in self.store.tasks if not t.done]
        self.reschedule()

    async def on_clear_all(self, widget):
        if await self.main_window.dialog(
            toga.ConfirmDialog("清除全部", "確定要刪除所有任務嗎？寵物好感度會保留。")
        ):
            self.store.tasks = []
            self.reschedule()


def main():
    return LightDay()
