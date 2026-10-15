"""腦力大掃除：把一大段自由文字拆成任務。

Pure Python (no Toga) so it can be unit-tested and reused on every platform.
"""

import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta


@dataclass
class Task:
    title: str
    kind: str = "flex"  # "fixed" = 固定行程, "flex" = 可自動排程
    minutes: int = 30
    category: str = "other"
    day: str | None = None  # ISO date: fixed date, or the day the scheduler chose
    time: str | None = None  # "HH:MM" (fixed events only)
    slot: str | None = None  # morning / noon / afternoon / evening / night
    preferred_day: str | None = None  # "週五讀英文" -> try Friday
    due: str | None = None  # "週五前交報告" -> must be on/before Friday
    group: str | None = None  # instances of a repeated task ("運動三次")
    weekly: bool = False  # fixed event repeating every week from `day` (課表)
    done: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
NUM = r"(?:\d{1,2}|[一二兩两三四五六七八九十]{1,3})"  # digits OR 中文, never mixed

WEEKDAYS = {c: i for i, c in enumerate("一二三四五六日")}
WEEKDAYS.update({"天": 6, **{str(i + 1): i for i in range(7)}})

DAY_RE = re.compile(r"(下|這|这|本)?(?:週|周|星期|禮拜|礼拜)([一二三四五六日天1-7])")
REL_DAYS = {"今天": 0, "今晚": 0, "明天": 1, "明晚": 1, "後天": 2, "后天": 2}
SLOT_WORDS = [
    ("早上", "morning"), ("上午", "morning"), ("早餐", "morning"),
    ("中午", "noon"), ("午餐", "noon"),
    ("下午", "afternoon"),
    ("傍晚", "evening"), ("晚上", "evening"), ("晚餐", "evening"),
    ("今晚", "evening"), ("明晚", "evening"),
    ("半夜", "night"), ("深夜", "night"),
]
SLOT_DEFAULT_TIME = {
    "morning": "09:00", "noon": "12:00", "afternoon": "14:00",
    "evening": "18:30", "night": "22:00",
}
DATE_RE = re.compile(r"(?<![\d:：])(\d{1,2})\s*[/月]\s*(\d{1,2})(?:日|號|号)?(?![\d:：])")
WEEKLY_RE = re.compile(r"每(?:個|个)?(?=週|周|星期|禮拜|礼拜)")
TIME_RE = re.compile(rf"(\d{{1,2}})[:：](\d{{2}})|({NUM})\s*[點点]\s*(半|\d{{1,2}}\s*分?)?")
RANGE_SEP_RE = re.compile(r"\s*(?:到|至|~|～|-|－|—)\s*")
COUNT_RE = re.compile(rf"({NUM})\s*次")
DUR_MIN_RE = re.compile(r"(\d+)\s*(?:分鐘|分钟|min)")
DUR_HR_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:個|个)?\s*(?:小時|小时|hr|h)(?![a-zA-Z])")

EVENT_RE = re.compile(
    r"吃飯|吃饭|聚餐|聚會|约|約|會議|开会|開會|上課|上课|面試|面试|考試|考试|"
    r"看醫生|看牙|門診|打工|上班|演唱會|電影|社團|家教"
)
DUE_RE = re.compile(r"交|截止|之前|以前|前|deadline|due", re.IGNORECASE)
FILLER_RE = re.compile(r"^(?:這週|这周|本週|本周|這禮拜|我|要|得|需要|想|還要|还要)+")

# (pattern, category, minutes) — first match wins
RULES = [
    (r"報告|报告|作業|作业|論文|论文|簡報|简报|寫|写", "study", 120),
    (r"讀|读|念書|唸書|複習|复习|預習|预习|背|章|考古題", "study", 90),
    (r"運動|运动|跑步|健身|游泳|瑜珈|瑜伽|騎車|散步|打球|重訓", "health", 45),
    (r"打掃|打扫|整理|洗衣|倒垃圾|煮飯", "chore", 30),
    (r"買|买|領|领|繳|缴|寄|取件|預約|预约|回信|回覆|打電話", "errand", 15),
]


def cn_to_int(text):
    if text.isdigit():
        return int(text)
    if "十" in text:
        tens, _, ones = text.partition("十")
        return CN_DIGITS.get(tens, 1) * 10 + CN_DIGITS.get(ones, 0)
    return CN_DIGITS.get(text)


def split_items(text):
    parts = re.split(r"[、，,；;。\n]+|\s+(?:和|還有|还有)\s+", text)
    return [p.strip() for p in parts if p.strip()]


def resolve_day(segment, today):
    """Return (date | None, matched text)."""
    if m := DATE_RE.search(segment):
        try:
            d = date(today.year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            d = None
        if d:
            if d < today - timedelta(days=60):  # "1/5" said in December = next year
                d = d.replace(year=today.year + 1)
            return d, m.group(0)
    for word, offset in REL_DAYS.items():
        if word in segment:
            return today + timedelta(days=offset), word
    m = DAY_RE.search(segment)
    if not m:
        return None, ""
    target = WEEKDAYS[m.group(2)]
    if m.group(1) == "下":  # 下週X = that weekday in next calendar week
        monday = today - timedelta(days=today.weekday()) + timedelta(days=7)
        return monday + timedelta(days=target), m.group(0)
    # 週X = the next time that weekday comes around (today counts)
    return today + timedelta(days=(target - today.weekday()) % 7), m.group(0)


def _clock(m):
    """(hour, minute, explicit_24h) from a TIME_RE match, or None."""
    if m.group(1):
        return int(m.group(1)), int(m.group(2)), True
    hour = cn_to_int(m.group(3))
    if hour is None:
        return None
    extra = (m.group(4) or "").strip()
    minute = 30 if extra == "半" else int(re.sub(r"\D", "", extra) or 0)
    return hour, minute, False


def resolve_time(segment, slot):
    """Return (start "HH:MM" | None, minutes | None, matched text).

    Understands "3點半", "18:30", and ranges like "10點到12點" / "10:10-12:00".
    """
    matches = [m for m in TIME_RE.finditer(segment) if _clock(m)]
    if not matches:
        return None, None, ""
    first, text = matches[0], matches[0].group(0)
    hour, minute, explicit = _clock(first)
    # "下午3點" -> 15:00; a bare "3點" is almost always afternoon too
    pm = slot in ("afternoon", "evening", "night") or (slot is None and 1 <= hour <= 6)
    if pm and hour < 12 and not (explicit and slot is None):
        hour += 12
    start = hour * 60 + minute

    minutes = None
    if len(matches) > 1 and RANGE_SEP_RE.fullmatch(segment[first.end():matches[1].start()]):
        end_h, end_m, _ = _clock(matches[1])
        end = end_h * 60 + end_m
        while end <= start and end_h < 12:  # "10點到2點" -> until 14:00
            end += 12 * 60
            end_h += 12
        if end > start:
            minutes = end - start
            text = segment[first.start():matches[1].end()]

    if hour > 23 or minute > 59:
        return None, None, ""
    return f"{hour:02d}:{minute:02d}", minutes, text


def estimate(segment):
    m = DUR_HR_RE.search(segment)
    explicit = round(float(m.group(1)) * 60) if m else None
    if explicit is None and (m := DUR_MIN_RE.search(segment)):
        explicit = int(m.group(1))
    for pattern, category, minutes in RULES:
        if re.search(pattern, segment):
            return category, explicit or minutes
    return "other", explicit or 30


def parse_item(segment, today):
    """Parse one item; returns a list (repeated items expand to several tasks)."""
    day, day_text = resolve_day(segment, today)
    slot, slot_text = None, ""
    for word, name in SLOT_WORDS:
        if word in segment:
            slot, slot_text = name, word
            break
    time, span, time_text = resolve_time(segment, slot)
    weekly = WEEKLY_RE.search(segment)
    is_event = bool(EVENT_RE.search(segment))
    category, minutes = estimate(segment)

    title = segment
    for piece in (DUR_HR_RE, DUR_MIN_RE):
        title = piece.sub("", title)
    count = 1
    if m := COUNT_RE.search(title):
        count = max(1, min(cn_to_int(m.group(1)) or 1, 7))
        title = title.replace(m.group(0), "")

    fixed = (day or slot or time) and is_event or (day and time)
    if fixed:
        for text in (weekly.group(0) if weekly else "", day_text, slot_text, time_text):
            if text:
                title = title.replace(text, "", 1)
    title = FILLER_RE.sub("", title.strip(" 　：:")).strip() or segment

    if fixed:
        when = day or today
        if weekly and day:  # 課表從「這週」那天開始算，這週已過的課也要顯示
            when = today - timedelta(days=today.weekday()) + timedelta(days=day.weekday())
        if category == "other":
            category = "class" if weekly or "課" in segment else "social"
            minutes = 90 if minutes == 30 else minutes
        return [Task(
            title=title,
            kind="fixed",
            minutes=span or minutes,
            category=category,
            day=when.isoformat(),
            time=time or SLOT_DEFAULT_TIME.get(slot, "18:30"),
            slot=slot,
            weekly=bool(weekly),
        )]

    due = preferred = None
    if day:
        if DUE_RE.search(segment):
            due = day.isoformat()
        else:
            preferred = day.isoformat()
        title = FILLER_RE.sub("", title.replace(day_text, "", 1).strip()).strip() or title

    group = uuid.uuid4().hex[:6] if count > 1 else None
    return [
        Task(
            title=f"{title} ({i + 1}/{count})" if count > 1 else title,
            minutes=minutes,
            category=category,
            preferred_day=preferred,
            due=due,
            group=group,
        )
        for i in range(count)
    ]


def parse_dump(text, today=None):
    today = today or date.today()
    tasks = []
    for segment in split_items(text):
        tasks.extend(parse_item(segment, today))
    return tasks
