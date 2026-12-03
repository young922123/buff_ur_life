"""Save everything to a single JSON file in the app's data folder."""

import json
from pathlib import Path

from .models import Task
from .assets import DEFAULT_PET, pet_key
from .theme import DEFAULT_THEME

DEFAULT_SETTINGS = {
    "pet": DEFAULT_PET,  # 名字見 assets.PETS
    "pet_name": "麻糬",
    "max_daily": 3,
    "day_minutes": 180,
    "day_start": 8,
    "day_end": 22,
    "remind_on": False,
    "remind_time": "21:00",
    "tutorial_done": False,  # the 使用教學 has been seen (shown on first launch)
    "theme": DEFAULT_THEME,
    "api_key": "",  # 留空 = 用環境變數 ANTHROPIC_API_KEY
    "user_name": "@buffurlife",  # 設定頁上方的名字
    "avatar": "",  # 設定頁上方大頭貼的圖檔（App 資料夾裡的複本），空白 = 預設圖
}


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.tasks = []
        self.settings = dict(DEFAULT_SETTINGS)
        self.affection = 0
        self.moods = {}  # ISO date -> "good" / "normal" / "tired"
        self.jar = []  # 好情緒罐罐：[{"day": ISO date, "text": ...}]
        self.pet_message = {}  # 最近一次 AI 排程時寵物說的話 {"day": ..., "text": ...}
        self.load()

    def load(self):
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.tasks = [Task.from_dict(t) for t in data.get("tasks", [])]
        settings = data.get("settings", {})
        if "pet" in settings:  # "阿奇" or a pet that was removed -> the default one
            settings["pet"] = pet_key(settings["pet"])
        self.settings.update(settings)
        self.affection = data.get("affection", 0)
        self.moods = data.get("moods", {})
        self.jar = data.get("jar", [])
        self.pet_message = data.get("pet_message", {})

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "tasks": [t.to_dict() for t in self.tasks],
            "settings": self.settings,
            "affection": self.affection,
            "moods": self.moods,
            "jar": self.jar,
            "pet_message": self.pet_message,
        }
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def remove(self, task_id):
        self.tasks = [t for t in self.tasks if t.id != task_id]
