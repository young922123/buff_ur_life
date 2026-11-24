"""AI 排程：用 Claude 把「腦力傾倒」整理成任務，並排進接下來兩週。

`make_plan()` 會呼叫 Claude API（直接用 HTTPS，不用 anthropic 套件：它在 Android 上裝不起來；
阻塞，請在背景執行緒呼叫）；
`apply_plan()` 是純 Python，把 Claude 回傳的 JSON 套用到任務上（可以單元測試）。
"""

import json
import os
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .assets import species
from .models import PRIORITIES, Task
from .scheduler import WEEKDAY_CN, occurs_on

MODEL = "claude-opus-5-5"
PET_KIND = {"cat": "貓", "dog": "狗", "bird": "鸚鵡"}
HORIZON_DAYS = 14

SYSTEM_PROMPT = """你是「輕日常」App 裡的排程助理。使用者多半是台灣的大學生，常常事情一多就焦慮，所以排程要實際、留餘裕。

你會收到 JSON：今天日期與現在時間、使用者偏好、今天的心情、已經存在的行程，以及一段新的「腦力傾倒」文字（可能是空的，代表只要重新排程）。

## 1. 把 brain_dump 拆成一件件事情（放進 new_tasks）
- fixed（固定行程）：有明確日期與時間、需要本人到場的事，例如上課、考試、上機考、聚餐、看醫生、開會、社團、運動會。填 day 與 time，minutes 是持續時間（沒說就估計）。
  - 課表這種每週重複的（「每週一10點到12點離散數學」）weekly=true，day 填「本週」那個星期幾的日期（即使已經過了）。
- flex（彈性任務）：可以自己找時間做的事，例如寫作業、讀書、報告、買東西、打掃。minutes 估計實際需要的時間；有期限就填 due（YYYY-MM-DD）與 due_time（HH:MM，沒說就 null；「今天交」「23:59 截止」之類要照寫）。
  - 「運動三次」要拆成三件 flex，標題加上 (1/3)、(2/3)、(3/3)。
- title 要短，去掉日期、時間、「要」「得」等贅字，例如「離散數學作業」「整理書桌」。
- priority：high＝3 天內到期、考試、或使用者說重要／很急；low＝沒有期限的小事；其他 normal。
- note：給卡片副標的一句繁體中文短語（15 字內），例如「重要！週日23:59截止」「普通，下週一截止」「較不緊急」「記得帶學生證」。
- 已經存在的行程不要重複建立。

## 2. 替所有未完成、未 pinned 的 flex 任務決定 day 與 time
已經存在的放進 schedule（用它的 id），新的直接在 new_tasks 裡填 day 與 time。規則：
- 只能排在 today 到 horizon_end 之間；排在今天的話，time 不能早於現在時間（無條件進位到下一個整點或半點）。
- 只能排在 day_start 到 day_end 之間，不能和 fixed 行程（含 weekly 的課、pinned 的任務）重疊，前後各留 10 分鐘。
- 每天的 flex 任務最多 max_tasks_per_day 件、合計不超過 minutes_per_day 分鐘（fixed 不算；已完成的 flex 要算進那天）。
- 有 due 的一定要在期限前排完；越急、越重要的越早排。
- 晚上 17:00 後有 fixed 行程的日子是「輕量日」：只排 15 分鐘以內的小事。
- mood=tired：今天最多排 1 件、總量減半，其他事往後挪。
- 同一組重複的事（例如 運動 (1/3)、(2/3)）不要排在同一天，也盡量不要連續兩天。
- 真的排不下就把 day 和 time 設為 null，並在 warnings 說明是哪件事、為什麼。
- fixed 行程彼此時間重疊時，在 warnings 提醒。

## 3. 刪除（放進 delete）
- 只有在 brain_dump 明確表示某個「已經存在的行程」不需要了，才刪除它：例如「明天社團取消了」「不用買牛奶了」「把週五的聚餐刪掉」「下週一不去看醫生了」。用它在 existing_tasks 裡的 id，reason 用一句繁體中文說明（15 字內），例如「社團取消了」。
- 固定行程改時間（「社團改到週四晚上」）：刪掉舊的，再在 new_tasks 建一個新的；不要留下重複的。
- 每週重複的課（weekly）刪掉會連同以後每一週一起刪；使用者只說「這週」不上的話，不要刪，改在 warnings 提醒他自己處理。
- 不確定使用者指的是哪一個、或只是隨口提到，都不要刪，改在 warnings 說明。brain_dump 是空的就絕對不要刪任何東西。
- 已經做完的事不要刪（那是完成，不是刪除）；排不下也不是刪除的理由。
- 刪掉的不要再出現在 schedule 或 new_tasks。

## 4. 其他
- warnings：繁體中文，每則一句；沒有就給空陣列。
- pet_message：使用者的寵物（看 pet）看完這份排程對主人說的一句話，25 字內，可愛、鼓勵、口語，用寵物的語氣（貓會「喵」、狗會「汪」、鸚鵡會「啾」）。
"""

NULLABLE_STRING = {"anyOf": [{"type": "string"}, {"type": "null"}]}

NEW_TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "kind": {"type": "string", "enum": ["fixed", "flex"]},
        "minutes": {"type": "integer"},
        "priority": {"type": "string", "enum": list(PRIORITIES)},
        "note": {"type": "string"},
        "day": {**NULLABLE_STRING, "description": "YYYY-MM-DD"},
        "time": {**NULLABLE_STRING, "description": "HH:MM, 24-hour"},
        "due": {**NULLABLE_STRING, "description": "YYYY-MM-DD"},
        "due_time": {**NULLABLE_STRING, "description": "HH:MM, 24-hour"},
        "weekly": {"type": "boolean"},
    },
    "required": [
        "title", "kind", "minutes", "priority", "note",
        "day", "time", "due", "due_time", "weekly",
    ],
    "additionalProperties": False,
}

ASSIGNMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "day": {**NULLABLE_STRING, "description": "YYYY-MM-DD"},
        "time": {**NULLABLE_STRING, "description": "HH:MM, 24-hour"},
    },
    "required": ["id", "day", "time"],
    "additionalProperties": False,
}

DELETE_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["id", "reason"],
    "additionalProperties": False,
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "new_tasks": {"type": "array", "items": NEW_TASK_SCHEMA},
        "schedule": {"type": "array", "items": ASSIGNMENT_SCHEMA},
        "delete": {"type": "array", "items": DELETE_SCHEMA},
        "warnings": {"type": "array", "items": {"type": "string"}},
        "pet_message": {"type": "string"},
    },
    "required": ["new_tasks", "schedule", "delete", "warnings", "pet_message"],
    "additionalProperties": False,
}


class PlanError(Exception):
    """A user-facing (繁體中文) error message."""


@dataclass
class Plan:
    new_tasks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    pet_message: str = ""
    unscheduled: list = field(default_factory=list)
    # existing tasks the user asked to remove: [(task, reason)]. apply_plan doesn't
    # remove them -- the app does, once the user confirms.
    deletions: list = field(default_factory=list)


def _task_for_prompt(t):
    data = {
        "id": t.id,
        "title": t.title,
        "kind": t.kind,
        "minutes": t.minutes,
        "priority": t.priority,
        "day": t.day,
        "time": t.time,
    }
    if t.kind == "fixed":
        data["weekly"] = t.weekly
    else:
        data.update(due=t.due, due_time=t.due_time, done=t.done, pinned=t.pinned)
    return data


def relevant_tasks(tasks, today):
    """Only send what matters for the next two weeks (keeps the prompt small)."""
    end = today + timedelta(days=HORIZON_DAYS)
    days = [today + timedelta(days=i) for i in range(HORIZON_DAYS + 1)]
    keep = []
    for t in tasks:
        if t.kind == "fixed":
            if any(occurs_on(t, d) for d in days):
                keep.append(t)
        elif not t.done:
            keep.append(t)  # every unfinished task must get (re)scheduled
        elif t.day and today.isoformat() <= t.day <= end.isoformat():
            keep.append(t)  # finished ones still count toward that day's load
    return keep


def build_request(dump, tasks, settings, today, now, mood):
    """The user message: everything Claude needs, as JSON."""
    rounded = (now.hour * 60 + now.minute + 29) // 30 * 30
    payload = {
        "today": f"{today.isoformat()} (週{WEEKDAY_CN[today.weekday()]})",
        "now": f"{min(rounded, 24 * 60 - 1) // 60:02d}:{min(rounded, 24 * 60 - 1) % 60:02d}",
        "horizon_end": (today + timedelta(days=HORIZON_DAYS)).isoformat(),
        "preferences": {
            "max_tasks_per_day": int(settings["max_daily"]),
            "minutes_per_day": int(settings["day_minutes"]),
            "day_start": f"{int(settings['day_start']):02d}:00",
            "day_end": f"{int(settings['day_end']):02d}:00",
        },
        "mood": mood,
        "pet": {
            "type": PET_KIND.get(species(settings.get("pet")), "貓"),
            "name": settings["pet_name"],
        },
        "existing_tasks": [_task_for_prompt(t) for t in relevant_tasks(tasks, today)],
        "brain_dump": dump,
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"  # a declined request retries on another model
TIMEOUT = 600  # s of silence on the connection (streamed answers keep sending)
RETRIES = 2  # like the SDK: retry rate limits, server errors and dropped connections


def _ssl_context():
    """HTTPS certificates: certifi's bundle if installed (Android has no system bundle
    Python can read), otherwise the platform default."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _read_stream(response, progress):
    """Read a streamed (SSE) Messages response. Returns (status, message-like dict).

    Every text block's text is joined in order: after a mid-stream fallback the
    fallback model continues the partial text in a new text block. An `error` event
    (e.g. overloaded) becomes a 529 so the caller retries.
    """
    message, texts, event = {}, [], None
    for raw in response:
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("event:"):
            event = line[6:].strip()
            continue
        if not line.startswith("data:"):
            continue
        try:
            data = json.loads(line[5:])
        except ValueError:
            continue
        kind = data.get("type", event)
        if kind == "message_start":
            message = data.get("message") or {}
            progress("thinking")
        elif kind == "content_block_delta":
            delta = data.get("delta") or {}
            if delta.get("type") == "text_delta":
                texts.append(delta.get("text", ""))
                progress("writing", "".join(texts))
        elif kind == "message_delta":
            message["stop_reason"] = (data.get("delta") or {}).get("stop_reason")
        elif kind == "error":
            return 529, {"error": data.get("error") or {}}
    message["content"] = [{"type": "text", "text": "".join(texts)}]
    return 200, message


def _post(body, key, progress=None):
    """POST to the Messages API (plain HTTPS: the anthropic SDK can't be installed on
    Android, because its dependencies need native builds). Returns (status, json).

    Streams the answer, so progress(stage, text=None) can report what's happening:
    "connecting", "thinking" (Claude has started), "writing" (with the text so far),
    "retry" (with the attempt number).
    """
    progress = progress or (lambda *args: None)
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "x-api-key": key,
            "anthropic-version": API_VERSION,
            "anthropic-beta": FALLBACK_BETA,
        },
        method="POST",
    )
    for attempt in range(RETRIES + 1):
        retry_after = None
        if attempt:
            progress("retry", attempt)
        progress("connecting")
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT, context=_ssl_context()) as r:
                status, payload = _read_stream(r, progress)
            if status == 200 or attempt == RETRIES:
                return status, payload
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read().decode("utf-8"))
            except ValueError:
                payload = {}
            retryable = e.code == 429 or e.code >= 500
            if e.headers.get("x-should-retry") == "false":
                retryable = False
            if not retryable or attempt == RETRIES:
                return e.code, payload
            retry_after = e.headers.get("retry-after")
        except (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError):
            if attempt == RETRIES:
                raise
        try:
            delay = min(float(retry_after), 30.0) if retry_after else 0.6 * 2 ** attempt
        except ValueError:
            delay = 0.6 * 2 ** attempt
        time.sleep(delay)


def make_plan(dump, tasks, settings, today=None, now=None, mood="normal", progress=None):
    """Ask Claude to parse `dump` and schedule everything. Returns the raw JSON dict.

    Blocking network call — run it off the UI thread. progress: see _post (it is
    called on this background thread).
    """
    today = today or date.today()
    now = now or datetime.now()
    key = (settings.get("api_key") or "").strip() or os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise PlanError(
            "找不到 Claude API key。請到「設定 › 隱私與資料」貼上，"
            "或設定環境變數 ANTHROPIC_API_KEY。"
        )
    body = {
        "model": MODEL,
        "max_tokens": 16000,
        "stream": True,  # long answer: streaming avoids timeouts and shows progress
        "fallbacks": "default",  # if a safety classifier declines, another model takes over
        "system": SYSTEM_PROMPT,
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": PLAN_SCHEMA},
        },
        "messages": [{
            "role": "user",
            "content": build_request(dump, tasks, settings, today, now, mood),
        }],
    }
    try:
        status, response = _post(body, key, progress)
    except (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError):
        raise PlanError("連不上 Claude，請檢查網路連線。")

    if status != 200:
        error = response.get("error") or {}
        kind, message = error.get("type", ""), error.get("message", "")
        if status == 401 or kind == "authentication_error":
            raise PlanError("Claude API key 無效，請到「設定 › 隱私與資料」重新輸入。")
        if status == 403 or kind == "permission_error":
            raise PlanError("這組 API key 沒有使用這個模型的權限。")
        if status == 402 or kind == "billing_error":
            raise PlanError("Claude 帳戶的額度或付款有問題，請到 Claude Console 查看。")
        if status == 429 or kind == "rate_limit_error":
            raise PlanError("一下子太多請求了，等一分鐘再試試。")
        if status >= 500:
            raise PlanError("Claude 暫時忙不過來，稍後再試一次。")
        raise PlanError(f"Claude 回傳錯誤（{status}）：{message or kind}")

    if response.get("stop_reason") == "refusal":
        raise PlanError("AI 沒辦法處理這段內容，換個說法試試。")
    if response.get("stop_reason") == "max_tokens":
        raise PlanError("一次丟太多事情了，分成幾次輸入試試。")
    text = next((b.get("text", "") for b in response.get("content", [])
                 if b.get("type") == "text"), "")
    try:
        return json.loads(text)
    except ValueError:
        raise PlanError("AI 回傳的格式怪怪的，再試一次。")


def _valid_day(value, lo=None, hi=None):
    try:
        d = date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None
    if d and ((lo and d < lo) or (hi and d > hi)):
        return None
    return d.isoformat() if d else None


def _valid_time(value):
    try:
        h, m = str(value).split(":")
        h, m = int(h), int(m)
    except (TypeError, ValueError):
        return None
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and 0 <= m < 60 else None


def apply_plan(data, tasks, today=None):
    """Apply Claude's JSON to `tasks` (mutates existing ones, returns a Plan).

    The new tasks are returned in `plan.new_tasks`; the caller adds them to the store.
    Anything Claude returns is validated: bad dates/times become None.
    """
    today = today or date.today()
    hi = today + timedelta(days=HORIZON_DAYS)
    plan = Plan(
        warnings=[str(w) for w in data.get("warnings", []) if w],
        pet_message=str(data.get("pet_message", "")).strip(),
    )

    by_id = {t.id: t for t in tasks}
    for item in data.get("delete", []):
        t = by_id.get(item.get("id"))
        if t is not None and all(t is not d for d, _ in plan.deletions):
            plan.deletions.append((t, str(item.get("reason") or "").strip()))
    deleted = {t.id for t, _ in plan.deletions}

    for item in data.get("schedule", []):
        t = by_id.get(item.get("id"))
        if not t or t.kind != "flex" or t.done or t.pinned or t.id in deleted:
            continue
        t.day = _valid_day(item.get("day"), today, hi)
        t.time = _valid_time(item.get("time")) if t.day else None

    for raw in data.get("new_tasks", []):
        title = str(raw.get("title", "")).strip()
        if not title:
            continue
        kind = raw.get("kind") if raw.get("kind") in ("fixed", "flex") else "flex"
        try:
            minutes = max(5, min(int(raw.get("minutes") or 30), 24 * 60))
        except (TypeError, ValueError):
            minutes = 30
        task = Task(
            title=title,
            kind=kind,
            minutes=minutes,
            priority=raw.get("priority") if raw.get("priority") in PRIORITIES else "normal",
            note=str(raw.get("note") or "").strip(),
            due=_valid_day(raw.get("due")),
            due_time=_valid_time(raw.get("due_time")),
            weekly=bool(raw.get("weekly")) and kind == "fixed",
        )
        if kind == "fixed":
            task.day = _valid_day(raw.get("day")) or today.isoformat()
            task.time = _valid_time(raw.get("time"))
        else:
            task.day = _valid_day(raw.get("day"), today, hi)
            task.time = _valid_time(raw.get("time")) if task.day else None
        plan.new_tasks.append(task)

    plan.unscheduled = [
        t for t in list(tasks) + plan.new_tasks
        if t.kind == "flex" and not t.done and not t.day and t.id not in deleted
    ]
    return plan
