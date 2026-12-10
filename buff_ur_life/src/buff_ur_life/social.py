"""好友 & 共享行事曆: the Supabase side (plain HTTPS to its REST API, like ai.py --
the supabase SDK can't be installed on Android).

Tables: supabase/schema.sql (run it once in the Supabase SQL editor).

Identity: there is no login yet. Each device gets a random user id and a 6-digit
好友 ID (saved in the settings) and a profile row is made for it. When login is added,
replace `ensure_profile` / the stored ids with the signed-in Supabase Auth user (see the
LOGIN markers below) and tighten the database policies.

All functions here block (network): call them off the UI thread.
"""

import json
import os
import random
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .models import Task

TIMEOUT = 15  # s
SHARE_PAST_DAYS = 14  # schedule items shared with friends: from two weeks ago...
SHARE_FUTURE_DAYS = 120  # ...to four months ahead (weekly classes always)


class SocialError(Exception):
    """A user-facing (繁體中文) error message."""


# ------------------------------------------------------------------ configuration

def _read_env(path):
    values = {}
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def config():
    """(url, publishable key) from the environment, src/.env (when running from the
    source tree) or resources/supabase.env (packaged with the app); (None, None) if none."""
    here = Path(__file__).resolve().parent
    found = {}
    for path in (here / "resources" / "supabase.env", here.parent / ".env"):
        found.update(_read_env(path))
    url = os.environ.get("SUPABASE_URL") or found.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or found.get("SUPABASE_PUBLISHABLE_KEY")
    return (url.rstrip("/"), key) if url and key else (None, None)


def configured():
    return config()[0] is not None


def _ssl_context():
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


# ------------------------------------------------------------------ REST

def _request(method, table, query=None, body=None, prefer=None):
    url, key = config()
    if url is None:
        raise SocialError("還沒設定 Supabase（找不到 SUPABASE_URL / SUPABASE_PUBLISHABLE_KEY）。")
    full = f"{url}/rest/v1/{table}"
    if query:
        full += "?" + urllib.parse.urlencode(query, safe=",.()*:")
    headers = {"apikey": key, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if prefer:
        headers["Prefer"] = prefer
    request = urllib.request.Request(full, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=_ssl_context()) as r:
            raw = r.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except ValueError:
            payload = {}
        if payload.get("code") == "PGRST205" or e.code == 404:
            raise SocialError("好友資料庫還沒建立：請在 Supabase 的 SQL Editor 執行 supabase/schema.sql。")
        if e.code in (401, 403):
            raise SocialError("Supabase 拒絕了這個請求（金鑰或權限設定有問題）。")
        if e.code == 409:
            raise _Conflict(payload.get("message", ""))
        raise SocialError(f"好友資料讀寫失敗（{e.code}）：{payload.get('message', '')}".strip("："))
    except (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError):
        raise SocialError("連不上好友伺服器，請檢查網路連線。")


class _Conflict(SocialError):
    pass


# ------------------------------------------------------------------ identity (LOGIN)

def ensure_profile(settings, name):
    """Make sure this device has a profile; returns (user_id, code, changed_settings).

    LOGIN: when accounts exist, the id becomes the Supabase Auth user id and this
    registration happens at sign-up instead.
    """
    user_id, code = settings.get("social_id"), settings.get("social_code")
    if user_id and code:
        return user_id, code, False
    user_id = user_id or str(uuid.uuid4())
    for _ in range(8):  # a random 6-digit code; try again on the (rare) clash
        code = f"{random.randrange(10 ** 6):06d}"
        try:
            _request("POST", "profiles", body={"id": user_id, "code": code, "name": name},
                     prefer="return=minimal")
            return user_id, code, True
        except _Conflict:
            existing = _request("GET", "profiles", {"id": f"eq.{user_id}", "select": "code"})
            if existing:  # our row was made earlier (settings weren't saved): keep its code
                return user_id, existing[0]["code"], True
    raise SocialError("暫時無法建立好友 ID，請稍後再試。")


# ------------------------------------------------------------------ profiles

PROFILE_FIELDS = "id,code,name,message,milk,schedule"


def get_profile(user_id):
    rows = _request("GET", "profiles", {"id": f"eq.{user_id}", "select": PROFILE_FIELDS})
    return rows[0] if rows else None


def update_profile(user_id, **fields):
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()
    _request("PATCH", "profiles", {"id": f"eq.{user_id}"}, body=fields, prefer="return=minimal")


def friends(user_id):
    """Your friends' profiles, in the order you added them."""
    links = _request("GET", "friendships", {"user_id": f"eq.{user_id}",
                                             "select": "friend_id,created_at",
                                             "order": "created_at.asc"}) or []
    ids = [row["friend_id"] for row in links]
    if not ids:
        return []
    rows = _request("GET", "profiles", {"id": f"in.({','.join(ids)})",
                                         "select": PROFILE_FIELDS}) or []
    by_id = {row["id"]: row for row in rows}
    return [by_id[i] for i in ids if i in by_id]


def add_friend(user_id, code):
    """Add the person whose 好友 ID is `code` (both ways). Returns their profile."""
    code = (code or "").strip()
    if not (len(code) == 6 and code.isdigit()):
        raise SocialError("好友 ID 是 6 位數字。")
    rows = _request("GET", "profiles", {"code": f"eq.{code}", "select": PROFILE_FIELDS})
    if not rows:
        raise SocialError("找不到這個好友 ID。")
    friend = rows[0]
    if friend["id"] == user_id:
        raise SocialError("這是你自己的 ID 喔。")
    _request("POST", "friendships",
             body=[{"user_id": user_id, "friend_id": friend["id"]},
                   {"user_id": friend["id"], "friend_id": user_id}],
             prefer="resolution=ignore-duplicates,return=minimal")
    return friend


# ------------------------------------------------------------------ shared schedules

def schedule_for_sharing(tasks, today=None):
    """Your fixed events and scheduled tasks, compact, for friends to see."""
    today = today or date.today()
    lo = (today - timedelta(days=SHARE_PAST_DAYS)).isoformat()
    hi = (today + timedelta(days=SHARE_FUTURE_DAYS)).isoformat()
    items = []
    for t in tasks:
        if not t.day or not (t.weekly or lo <= t.day <= hi):
            continue
        items.append({"t": t.title, "k": t.kind, "d": t.day, "h": t.time,
                      "m": t.minutes, "w": bool(t.weekly)})
    items.sort(key=lambda i: (i["d"], i["h"] or ""))
    return items


def tasks_from_shared(items):
    """A friend's shared schedule as Task objects (for the calendar views)."""
    tasks = []
    for i in items or []:
        try:
            tasks.append(Task(str(i["t"]), kind=i.get("k") or "fixed", day=i.get("d"),
                              time=i.get("h"), minutes=int(i.get("m") or 60),
                              weekly=bool(i.get("w"))))
        except (KeyError, TypeError, ValueError):
            continue
    return tasks
