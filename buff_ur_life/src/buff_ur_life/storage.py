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
    "notify_tasks": True,  # Windows: a notification when a task / event's time comes
    "tutorial_done": False,  # the 使用教學 has been seen (shown on first launch)
    "theme": DEFAULT_THEME,
    "api_key": "",  # 留空 = 用環境變數 ANTHROPIC_API_KEY
    "user_name": "@buffurlife",  # 設定頁上方的名字
    "avatar": "",  # 設定頁上方大頭貼的圖檔（App 資料夾裡的複本），空白 = 預設圖
    "auth": None,  # the signed-in account's session (social.sign_in), None = not signed in
    "login_skipped": False,  # 「略過」 on the login screen: don't show it at start any more
    "data_owner": None,  # account id whose data this is (None = made before signing in)
}

# Settings that stay on this device: never in the cloud backup, kept when one is restored.
LOCAL_ONLY = ("api_key", "avatar", "auth", "login_skipped", "data_owner", "cloud_dirty",
              "tutorial_done", "profile_for", "tray_hint_shown")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.tasks = []
        self.settings = dict(DEFAULT_SETTINGS)
        self.affection = 0
        self.moods = {}  # ISO date -> "good" / "normal" / "tired"
        self.jar = []  # 好情緒罐罐：[{"day": ISO date, "text": ...}]
        self.pet_message = {}  # 最近一次 AI 排程時寵物說的話 {"day": ..., "text": ...}
        self.streak = {}  # 連續天數 {"count": ..., "day": 最後一次 +1 的日期}（streak.py）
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
        self.streak = data.get("streak", {})

    on_save = None  # called after every save (the app uses it for the cloud backup)

    def to_dict(self):
        return {
            "tasks": [t.to_dict() for t in self.tasks],
            "settings": self.settings,
            "affection": self.affection,
            "moods": self.moods,
            "jar": self.jar,
            "pet_message": self.pet_message,
            "streak": self.streak,
        }

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                             encoding="utf-8")
        if self.on_save is not None:
            self.on_save()

    def cloud_data(self):
        """What goes into the account's cloud backup (everything but LOCAL_ONLY settings)."""
        data = self.to_dict()
        data["settings"] = {k: v for k, v in self.settings.items() if k not in LOCAL_ONLY}
        return data

    def restore_cloud_data(self, data):
        """Replace this device's data with an account's backup (LOCAL_ONLY settings stay)."""
        local = {k: self.settings.get(k) for k in LOCAL_ONLY}
        self.tasks = [Task.from_dict(t) for t in data.get("tasks", [])]
        self.settings = dict(DEFAULT_SETTINGS)
        settings = dict(data.get("settings", {}))
        if "pet" in settings:
            settings["pet"] = pet_key(settings["pet"])
        self.settings.update(settings)
        self.settings.update(local)
        self.affection = data.get("affection", 0)
        self.moods = data.get("moods", {})
        self.jar = data.get("jar", [])
        self.pet_message = data.get("pet_message", {})
        self.streak = data.get("streak", {})

    def clear_data(self):
        """Start empty (a new account on a device whose data belongs to another one)."""
        self.restore_cloud_data({"settings": {k: v for k, v in self.settings.items()
                                              if k not in LOCAL_ONLY}})

    def remove(self, task_id):
        self.tasks = [t for t in self.tasks if t.id != task_id]
