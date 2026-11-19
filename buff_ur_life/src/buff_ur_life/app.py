"""
輕日常 buff_ur_life — 把腦袋裡的事丟給 AI（Claude）整理、排程，還有一隻陪你的寵物。
"""

import asyncio
import copy
import os
import random
import sys
from datetime import date, datetime, timedelta

import toga
from toga.style.pack import BOLD, CENTER, COLUMN, ROW, Pack

from . import assets, pet
from . import theme as themes
from .ai import PlanError, apply_plan, make_plan
from .calendar_view import DayBlock, MonthView
from .models import PRIORITY_LABEL, Task
from .scheduler import WEEKDAY_CN, fmt_day, fmt_header, items_on, subtitle
from .storage import Store
from .widgets import (
    ArrowHeader, Drawn, Heading, NavBar, PetView, Pill, RoundButton, DesktopPet, Segmented,
    TaskCard,
)

HOME, SCHEDULE, ADD, MOOD, SETTINGS = range(5)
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


class BuffUrLife(toga.App):
    def startup(self):
        # BUFF_UR_LIFE_DATA lets you try the app with a separate data file
        self.store = Store(os.environ.get("BUFF_UR_LIFE_DATA") or self.paths.data / "buff_ur_life.json")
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
        self.pending_dump = ""
        self.editing = None  # (task, is_new) while the editor is open
        self.busy = False
        self.reminded = None

        self.main_window = toga.MainWindow(title="輕日常", size=(430, 820))
        self.build_ui()
        self.main_window.show()
        self.loop.create_task(self.reminder_loop())

    # ------------------------------------------------------------ helpers

    @property
    def today(self):
        return date.today()

    @property
    def species(self):
        return assets.species(self.store.settings["pet"])

    @property
    def mood(self):
        return self.store.moods.get(self.today.isoformat(), "normal")

    def label(self, text, size=12, bold=False, color=None, align=None, **style):
        style = dict(font_size=size, color=color or self.t["heading"],
                     background_color=self.t["bg"], **style)
        if bold:
            style["font_weight"] = BOLD
        if align:
            style["text_align"] = align
        return toga.Label(text, style=Pack(**style))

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
            lbl.text = text

    # ------------------------------------------------------------ layout

    def build_ui(self):
        """(Re)build every page with the current theme."""
        pet_view = getattr(self, "pet_view", None)
        if pet_view is not None:
            pet_view.stop_animation()
        self.t = themes.get(self.store.settings["theme"])
        self.status_labels = []
        self.pages = [
            self.build_home(), self.build_schedule(), self.build_add(),
            self.build_mood(), self.build_settings(),
        ]
        self.scroll = toga.ScrollContainer(
            horizontal=False, style=Pack(flex=1, background_color=self.t["bg"])
        )
        self.nav = NavBar(self.t, self.page, self.show_page)
        nav_box = toga.Box(children=[self.nav.canvas],
                           style=Pack(direction=COLUMN, margin=(4, 24, 14, 24),
                                      background_color=self.t["bg"]))
        # 左下角的桌面寵物，在導覽列正上方；換頁時原地跑一下
        self.desk_pet = DesktopPet(self.t)
        pet_box = toga.Box(children=[self.desk_pet.canvas],
                           style=Pack(direction=ROW, margin=(0, 24, 0, 24),
                                      background_color=self.t["bg"]))
        Drawn.on_swipe = self.swipe_page
        self.main_window.content = toga.Box(
            children=[self.scroll, pet_box, nav_box],
            style=Pack(direction=COLUMN, background_color=self.t["bg"]),
        )
        self.refresh()
        self.show_page(self.page)

    def show_page(self, index):
        if index == ADD and self.page != ADD and not self.editing:
            self.refresh_add()
        old = self.page
        self.page = index
        self.nav.select(index)
        if index != old:
            self.desk_pet.run(index - old)
        self.scroll.content = self.pages[index]
        self.scroll.vertical_position = 0

    def swipe_page(self, step):
        """左滑 (step=+1) 到下一頁、右滑 (step=-1) 到上一頁；寵物跟著跑過去。"""
        index = self.page + step
        if 0 <= index < len(self.pages):
            self.show_page(index)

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
        self.date_pill = Pill(self.t, fmt_header(self.today), height=58, size=20)
        self.pet_view = PetView(self.t, s["pet"], "")
        pat = Pill(self.t, "摸摸", height=38, size=13, bold=False, width=112,
                   bg=self.t["accent"], fg=self.t["accent_text"], on_press=lambda w: self.on_pat())
        self.home_list = self.column(gap=8)
        self.home_cards = []
        page.add(self.date_pill.canvas, self.pet_view.canvas, self.centered(pat.canvas),
                 Heading(self.t, "今日任務").canvas, self.home_list)
        return page

    def today_items(self):
        return items_on(self.store.tasks, self.today)

    def refresh_home(self, rebuild_cards=True):
        items = self.today_items()
        flex = [x for x in items if x.kind == "flex"]
        done = sum(x.done for x in flex)
        self.date_pill.set_text(fmt_header(self.today))
        msg = self.store.pet_message
        if msg.get("day") == self.today.isoformat() and msg.get("text"):
            line = msg["text"]
        else:
            line = pet.status(self.species, len(flex), done, self.mood)
        state = "complete" if flex and done == len(flex) else (
            "sleepy" if self.mood == "tired" else "normal"
        )
        self.home_pet_message, self.home_pet_state = line, state
        self.pet_view.show(line, state)

        if not rebuild_cards:
            for card in self.home_cards:
                card.redraw()
            return

        self.home_list.clear()
        self.home_cards = []
        if not items:
            self.home_list.add(self.label("今天沒有任務，好好休息 ☕", 12, color=self.t["sub"],
                                          align=CENTER, margin_top=8))
        for task in items:
            card = TaskCard(self.t, task, subtitle(task, self.today),
                            on_check=self.on_home_toggle, on_open=self.open_editor)
            self.home_cards.append(card)
            self.home_list.add(card.canvas)

    def on_pat(self):
        self.store.affection += 1
        self.store.save()
        self.pet_view.pat(
            pet.pat_line(self.species), self.home_pet_message, self.home_pet_state
        )

    def on_toggle(self, task):
        if task.kind == "fixed":
            self.open_editor(task)
            return
        self.toggle_task(task)

    def on_home_toggle(self, task):
        self.toggle_task(task)

    def toggle_task(self, task):
        task.done = not task.done
        if task.done:
            self.store.affection += 1
            if task.kind == "flex":
                left = sum(1 for x in self.today_items() if x.kind == "flex" and not x.done)
                if task.day == self.today.isoformat() and left == 0:
                    self.store.pet_message = {
                        "day": self.today.isoformat(),
                        "text": f"今天的任務全部完成！\n{pet.sound(self.species)}"
                                f"～你超棒！",
                    }
        self.store.save()
        self.refresh_home(rebuild_cards=False)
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
        self.week_box.add(self.week_header.canvas, self.week_days, self.week_unscheduled,
                          self.centered(replan.canvas), week_status)

        # 月計劃
        self.month_view = MonthView(
            self.t, lambda: self.store.tasks, lambda d: self.refresh_agenda(), self.open_editor
        )
        self.month_header = ArrowHeader(self.t, self.month_view.title,
                                        lambda: self.shift_month(-1), lambda: self.shift_month(1))
        self.agenda = self.column(gap=6)
        self.agenda_cards = []
        self.month_box = self.column(gap=10)
        self.month_box.add(self.month_header.canvas, self.month_view.canvas, self.agenda)
        return page

    def on_schedule_tab(self, index):
        self.schedule_tab = index
        self.refresh_schedule()
        self.scroll.vertical_position = 0

    def shift_week(self, step):
        self.week_start += timedelta(weeks=step)
        self.refresh_week()

    def shift_month(self, step):
        self.month_view.shift(step)
        self.month_header.set_text(self.month_view.title)

    def refresh_schedule(self):
        self.schedule_body.clear()
        if self.schedule_tab == 0:
            self.schedule_body.add(self.week_box)
            self.refresh_week()
        else:
            self.schedule_body.add(self.month_box)
            self.month_view.redraw()
            self.refresh_agenda()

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
                             last=i == 6)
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

    def refresh_agenda(self):
        day = self.month_view.selected
        self.agenda.clear()
        self.agenda_cards = []
        self.agenda.add(self.label(fmt_day(day), 14, bold=True, margin_top=4))
        items = items_on(self.store.tasks, day)
        if not items:
            self.agenda.add(self.label("這天沒有行程 ☕", 12, color=self.t["sub"]))
        for task in items:
            card = TaskCard(self.t, task, subtitle(task, self.today),
                            on_check=self.on_toggle, on_open=self.open_editor)
            self.agenda_cards.append(card)
            self.agenda.add(card.canvas)

    # ------------------------------------------------------------ 新增

    def build_add(self):
        page = self.page_box()
        self.dump_input = toga.MultilineTextInput(
            placeholder=DUMP_PLACEHOLDER, style=self.input_style(height=200)
        )
        go = Pill(self.t, "AI 整理並排程 ✨", height=50, size=15, width=240,
                  bg=self.t["accent"], fg=self.t["accent_text"],
                  on_press=lambda w: asyncio.ensure_future(self.on_dump()))
        add_status = self.label("", 11, color=self.t["sub"], align=CENTER)
        self.status_labels.append(add_status)
        self.add_body = self.column(gap=8)
        page.add(
            Pill(self.t, "新增行程", height=56, size=20).canvas,
            self.dump_input,
            self.mic_block(self.dump_input, self.t["accent"]),
            self.centered(go.canvas),
            add_status,
            self.add_body,
        )
        return page

    def refresh_add(self):
        if self.editing:
            return
        self.add_body.clear()
        is_pending = self.pending_plan is not None
        heading = "AI 整理草稿（尚未加入行程）" if is_pending else "AI 整理結果"
        self.add_body.add(self.label(heading, 13, color=self.t["sub"], align=CENTER,
                                     margin_top=6))
        if is_pending:
            results = self.pending_plan.new_tasks
        else:
            by_id = {x.id: x for x in self.store.tasks}
            results = [by_id[i] for i in self.last_new if i in by_id]
        if not results:
            message = (
                "這次沒有新增任務；若有既有行程調整，會列在下方。"
                if is_pending else "把事情丟進上面的框框，按「AI 整理並排程」"
            )
            self.add_body.add(self.label(message, 11, color=self.t["sub"], align=CENTER))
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
            plus = RoundButton(self.t, "plus", 64, self.t["accent"],
                               lambda w: self.open_editor(None))
            self.add_body.add(self.centered(plus.canvas))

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
        self.status("🐾 AI 正在幫你整理、排程……")
        self.pet_view.show("讓我想想喔……", "normal")
        settings, mood, today, now = dict(self.store.settings), self.mood, self.today, datetime.now()
        original_tasks = copy.deepcopy(self.store.tasks) if defer else None
        tasks = copy.deepcopy(self.store.tasks) if defer else list(self.store.tasks)
        try:
            data = await asyncio.get_running_loop().run_in_executor(
                None, lambda: make_plan(dump, tasks, settings, today, now, mood)
            )
        except PlanError as e:
            self.status("")
            self.refresh_home()
            await self.main_window.dialog(toga.ErrorDialog("AI 排程失敗", str(e)))
            return None
        finally:
            self.busy = False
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
            self.plan_warnings = plan.warnings
            if plan.unscheduled:
                plan.warnings.append(
                    f"有 {len(plan.unscheduled)} 件事這兩週排不下，在「行程」頁最下面"
                )
            self.status("草稿已整理，確認後才會加入行程")
            self.refresh()
            return plan

        plan = apply_plan(data, self.store.tasks, today)
        self.store.tasks.extend(plan.new_tasks)
        if plan.pet_message:
            self.store.pet_message = {"day": today.isoformat(), "text": plan.pet_message}
        if plan.unscheduled:
            plan.warnings.append(f"有 {len(plan.unscheduled)} 件事這兩週排不下，在「行程」頁最下面")
        self.store.save()
        self.status(f"✨ 排好了（{now:%H:%M}）")
        self.refresh()
        return plan

    def confirm_pending_plan(self, widget=None):
        if self.pending_plan is None:
            return
        originals = {task.id: task for task in self.pending_original_tasks}
        updates = {task.id: task for task in self.pending_existing_tasks}
        current = {task.id: task for task in self.store.tasks}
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
        plan = self.pending_plan
        self.store.tasks.extend(plan.new_tasks)
        if plan.pet_message:
            self.store.pet_message = {"day": self.today.isoformat(), "text": plan.pet_message}
        self.last_new = [task.id for task in plan.new_tasks]
        self.pending_plan = None
        self.pending_existing_tasks = []
        self.pending_original_tasks = []
        self.pending_existing_ids = set()
        self.pending_dump = ""
        self.store.save()
        self.status("已確認，任務已加入行程")
        self.refresh()

    def cancel_pending_plan(self, widget=None):
        if self.pending_plan is None:
            return
        self.pending_plan = None
        self.pending_existing_tasks = []
        self.pending_original_tasks = []
        self.pending_existing_ids = set()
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
        await self.main_window.dialog(toga.InfoDialog(
            "語音輸入",
            "點一下輸入框，再按鍵盤上的麥克風（手機）\n或 Win+H（Windows）、按兩下 Fn（Mac）就能用說的。",
        ))

    # ------------------------------------------------------------ 編輯任務

    def open_editor(self, task):
        """Edit a task (or create one when `task` is None) on the 新增 page."""
        is_new = task is None
        task = task or Task(title="")
        self.editing = (task, is_new)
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

        def row(*children):
            return toga.Box(children=list(children),
                            style=Pack(direction=ROW, gap=8, background_color=t["bg"]))

        form = self.column(gap=8)
        form.add(
            self.label("新增任務" if is_new else "編輯任務", 15, bold=True, margin_top=6),
            self.label("標題", 11, color=t["sub"]), self.ed_title,
            self.label("類型", 11, color=t["sub"]), self.ed_kind,
            self.label("重要程度", 11, color=t["sub"]), self.ed_priority,
            self.label("日期 / 時間", 11, color=t["sub"]), row(self.ed_day, self.ed_time),
            self.label("期限", 11, color=t["sub"]), row(self.ed_due, self.ed_due_time),
            row(self.label("需要幾分鐘", 11, color=t["sub"], margin_top=6), self.ed_minutes),
            self.ed_weekly,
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
        self.add_body.clear()
        self.add_body.add(form)
        self.show_page(ADD)
        self.scroll.vertical_position = self.scroll.max_vertical_position

    def close_editor(self, widget=None):
        self.editing = None
        self.refresh_add()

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
        task.pinned = kind == "flex" and day is not None  # 你自己指定的時間，AI 不會再移動
        if self._is_pending_task(task):
            self.editing = None
            self.refresh_add()
            return
        if is_new:
            self.store.tasks.append(task)
            self.last_new.append(task.id)
        self.store.save()
        self.editing = None
        self.refresh()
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
                self.refresh_add()
                return
            if self._is_pending_existing_task(task):
                self.editing = None
                self.pending_existing_ids.discard(task.id)
                self.refresh_add()
                return
            self.store.remove(task.id)
            self.store.save()
            self.editing = None
            self.refresh()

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
        self.mood_body = self.column(gap=8)
        page.add(seg.canvas, self.mood_prompt, self.mood_input,
                 self.mic_block(self.mood_input, t["accent"]),
                 self.centered(self.mood_button.canvas), self.mood_reply, self.mood_body)
        return page

    def on_mood_tab(self, index):
        self.mood_tab = index
        self.mood_reply.text = ""
        self.refresh_mood()

    def refresh_mood(self):
        good = self.mood_tab == 0
        self.mood_prompt.text = "今天發生了什麼有趣的事?" if good else "有什麼不愉快的事情嗎?"
        # (Canvas text can't draw color emoji like 🫙 on Windows, so plain text here)
        self.mood_button.set_text("放進罐罐" if good else "揉一揉丟掉")
        self.mood_body.clear()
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
                    toga.Label(item["text"], style=Pack(
                        font_size=12, color=self.t["title"], background_color=self.t["card"])),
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
            self.mood_reply.text = f"{self.store.settings['pet_name']}：{pet.emotion_reply(pet_type, True)}"
            self.refresh_mood()
            return
        self.mood_reply.text = f"{self.store.settings['pet_name']}：{pet.emotion_reply(pet_type, False)}"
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
        t, s = self.t, self.store.settings
        page = self.page_box()

        def section(title):
            return Pill(t, title, height=40, size=15, width=200, align="left",
                        bg=t["nav"] if not t.get("dark") else t["card"],
                        fg=t["title"] if t.get("dark") else "#111111").canvas

        def field(text, widget):
            return toga.Box(
                children=[self.label(text, 12, margin_top=6, width=130), widget],
                style=Pack(direction=ROW, gap=8, background_color=t["bg"], margin_left=12),
            )

        self.set_pet = toga.Selection(
            items=(pets := assets.available_pets(t.get("dark"))),
            value=s["pet"] if s["pet"] in pets else pets[0],
            style=Pack(flex=1))
        self.set_name = toga.TextInput(value=s["pet_name"], style=self.input_style(flex=1))
        self.set_max = toga.Selection(items=["1", "2", "3", "4", "5"], value=str(s["max_daily"]),
                                      style=Pack(flex=1))
        self.set_minutes = toga.NumberInput(min=30, max=720, step=15, value=int(s["day_minutes"]),
                                            style=Pack(flex=1))
        self.set_start = toga.NumberInput(min=0, max=23, value=int(s["day_start"]),
                                          style=Pack(flex=1))
        self.set_end = toga.NumberInput(min=1, max=24, value=int(s["day_end"]), style=Pack(flex=1))
        self.set_remind = toga.Switch("每天提醒我看今日任務", value=bool(s["remind_on"]),
                                      style=Pack(color=t["heading"], background_color=t["bg"],
                                                 margin_left=12))
        self.set_remind_time = toga.TextInput(value=s["remind_time"], placeholder="21:00",
                                              style=self.input_style(flex=1))
        self.set_theme = toga.Selection(items=list(themes.THEMES), value=s["theme"],
                                        style=Pack(flex=1))
        self.set_key = toga.PasswordInput(value=s.get("api_key", ""),
                                          placeholder="sk-ant-…（空白 = 用 ANTHROPIC_API_KEY）",
                                          style=self.input_style(flex=1))

        page.add(
            self.label("設定", 22, bold=True, align=CENTER, color=t["title"]),
            section("我的毛孩"),
            field("寵物", self.set_pet),
            field("名字", self.set_name),
            section("排程偏好"),
            field("每天最多幾件事", self.set_max),
            field("每天可用分鐘", self.set_minutes),
            field("一天從幾點開始", self.set_start),
            field("到幾點結束", self.set_end),
            section("提醒設定"),
            self.set_remind,
            field("通知時間", self.set_remind_time),
            self.label("（App 開著時會跳出提醒）", 10, color=t["sub"], margin_left=12),
            section("外觀設定"),
            field("主題", self.set_theme),
            section("隱私與資料"),
            field("Claude API key", self.set_key),
            self.label("按「AI 整理」時，你輸入的文字和兩週內的行程會傳給 Claude API 來排程；"
                       "情緒罐罐的內容不會傳出去。資料都存在這台裝置上。",
                       10, color=t["sub"], margin=(0, 12)),
            toga.Button("儲存設定", on_press=lambda w: asyncio.ensure_future(self.on_save_settings()),
                        style=Pack(margin_top=8)),
            toga.Button("清除已完成的任務", on_press=self.on_clear_done),
            toga.Button("清除全部資料",
                        on_press=lambda w: asyncio.ensure_future(self.on_clear_all())),
        )
        return page

    async def on_save_settings(self):
        s = self.store.settings
        try:
            remind_time = valid_time(self.set_remind_time.value) or "21:00"
        except ValueError as e:
            await self.main_window.dialog(toga.ErrorDialog("再檢查一下", str(e)))
            return
        start, end = int(self.set_start.value or 8), int(self.set_end.value or 22)
        if end <= start:
            await self.main_window.dialog(toga.ErrorDialog("再檢查一下", "結束時間要比開始晚"))
            return
        prefs_before = (s["max_daily"], s["day_minutes"], s["day_start"], s["day_end"])
        s.update(
            pet=self.set_pet.value,
            pet_name=self.set_name.value.strip() or "麻糬",
            max_daily=int(self.set_max.value),
            day_minutes=int(self.set_minutes.value or 180),
            day_start=start, day_end=end,
            remind_on=bool(self.set_remind.value), remind_time=remind_time,
            theme=self.set_theme.value,
            api_key=self.set_key.value.strip(),
        )
        self.store.save()
        self.build_ui()  # 主題、寵物可能改了
        prefs_changed = prefs_before != (s["max_daily"], s["day_minutes"], s["day_start"],
                                         s["day_end"])
        if prefs_changed and any(x.kind == "flex" and not x.done for x in self.store.tasks):
            if await self.main_window.dialog(toga.QuestionDialog(
                "已儲存", "排程偏好改了，要請 AI 照新的偏好重新排程嗎？"
            )):
                await self.run_ai("")
        else:
            await self.main_window.dialog(toga.InfoDialog("已儲存", "設定已更新 ✨"))

    def on_clear_done(self, widget):
        self.store.tasks = [x for x in self.store.tasks if not x.done]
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

    async def reminder_loop(self):
        while True:
            await asyncio.sleep(20)
            s = self.store.settings
            now = datetime.now()
            if not s["remind_on"] or now.strftime("%H:%M") != s["remind_time"]:
                continue
            if self.reminded == now.date():
                continue
            self.reminded = now.date()
            left = [x for x in self.today_items() if not x.done or x.kind == "fixed"]
            if left:
                body = "\n".join(f"• {x.time} {x.title}" if x.time else f"• {x.title}"
                                 for x in left)
            else:
                body = "今天的事都做完了，好好休息！"
            await self.main_window.dialog(toga.InfoDialog(
                f"{self.store.settings['pet_name']} 提醒你 · 週{WEEKDAY_CN[now.weekday()]}", body
            ))


def main():
    return BuffUrLife()
