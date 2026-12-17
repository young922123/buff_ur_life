"""資料模型：一件任務 / 行程。"""

import uuid
from dataclasses import asdict, dataclass, field

PRIORITIES = ("high", "normal", "low")
PRIORITY_LABEL = {"high": "重要", "normal": "普通", "low": "較不緊急"}


@dataclass
class Task:
    title: str
    kind: str = "flex"  # "fixed" = 固定行程（上課、考試、聚餐），"flex" = 讓 AI 找時間做
    minutes: int = 30
    priority: str = "normal"  # high / normal / low -> 卡片上的圓點顏色
    note: str = ""  # AI 寫的一句話副標，例如「重要！週日23:59截止」
    day: str | None = None  # ISO date：固定行程的日期，或 AI 幫你排的那天
    time: str | None = None  # "HH:MM"
    due: str | None = None  # 期限（ISO date）
    due_time: str | None = None  # 期限時間 "HH:MM"
    weekly: bool = False  # 每週重複的固定行程（課表），從 `day` 那週開始
    pinned: bool = False  # 使用者手動指定了日期時間，AI 重新排程時不要動
    done: bool = False
    shared: bool = True  # 固定行程：好友在「好友 › 行事曆」看得到（任務從不給好友看）
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        task = cls(**known)
        if task.priority not in PRIORITIES:
            task.priority = "normal"
        return task
