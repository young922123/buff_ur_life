"""Save everything to a single JSON file in the app's data folder."""

import json
from pathlib import Path

from .brain import Task

DEFAULT_SETTINGS = {
    "pet_type": "cat",
    "pet_name": "麻糬",
    "max_daily": 3,
    "day_minutes": 180,
}


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.tasks = []
        self.settings = dict(DEFAULT_SETTINGS)
        self.affection = 0
        self.moods = {}  # ISO date -> "good" / "normal" / "tired"
        self.load()

    def load(self):
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.tasks = [Task.from_dict(t) for t in data.get("tasks", [])]
        self.settings.update(data.get("settings", {}))
        self.affection = data.get("affection", 0)
        self.moods = data.get("moods", {})

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "tasks": [t.to_dict() for t in self.tasks],
            "settings": self.settings,
            "affection": self.affection,
            "moods": self.moods,
        }
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def remove(self, task_id):
        self.tasks = [t for t in self.tasks if t.id != task_id]
