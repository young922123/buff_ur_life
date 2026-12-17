"""帳號、好友、共享行事曆、雲端備份: the Supabase side (plain HTTPS to its REST and Auth
APIs, like ai.py -- the supabase SDK can't be installed on Android).

Tables and access rules: supabase/schema.sql (run it in the Supabase SQL editor).

Accounts are Supabase Auth email + password accounts. The 帳號 a user types can be an
email, or a plain user name (letters, digits, . _ -), which becomes
"<name>@buffurlife.app" -- that only works when the project doesn't require email
confirmation (Authentication -> Sign In / Providers -> Email -> "Confirm email" off),
since nobody can open mail sent there; sign_up checks this first.

Signed in, every request carries the user's access token, so the database rules can
let each user change only their own rows. The app keeps the session (tokens) in its
settings and refreshes it when it expires.

All functions here block (network): call them off the UI thread.
"""

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
import re
import threading
import time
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
    token = access_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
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
        if e.code == 401 or payload.get("code") in ("PGRST301", "PGRST303"):
            raise SocialError("登入已過期，請重新登入。")
        if e.code == 403 or payload.get("code") == "42501":
            raise SocialError("沒有權限（請確認已登入，且 Supabase 已執行最新的 supabase/schema.sql）。")
        if e.code == 409:
            raise _Conflict(payload.get("message", ""))
        if payload.get("code") in ("42703", "PGRST204") and "avatar" in payload.get("message", ""):
            raise _NoAvatarColumn("資料庫還沒有大頭貼欄位：請在 Supabase 重新執行 supabase/schema.sql。")
        raise SocialError(f"好友資料讀寫失敗（{e.code}）：{payload.get('message', '')}".strip("："))
    except (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError):
        raise SocialError("連不上好友伺服器，請檢查網路連線。")


class _Conflict(SocialError):
    pass


class _NoAvatarColumn(SocialError):
    pass


# ------------------------------------------------------------------ accounts (Supabase Auth)

USERNAME_DOMAIN = "buffurlife.app"  # a user name "amy" signs in as amy@buffurlife.app
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 6  # Supabase's default minimum

_session = {"value": None, "on_change": None}  # the signed-in session (see use_session)
_session_lock = threading.Lock()


def use_session(session, on_change=None):
    """Tell this module who is signed in (a dict from sign_in, or None). on_change(session)
    is called -- from a background thread -- when a refresh replaces the tokens."""
    _session["value"], _session["on_change"] = session, on_change


def current_session():
    return _session["value"]


def account_email(account):
    """What the user typed as 帳號 -> the email Supabase knows it by."""
    account = (account or "").strip()
    if "@" in account:
        if not EMAIL_RE.match(account):
            raise SocialError("電子郵件的格式不對。")
        return account.lower()
    if not USERNAME_RE.match(account):
        raise SocialError("帳號請用 3–30 個英文字母、數字或 . _ -。")
    return f"{account.lower()}@{USERNAME_DOMAIN}"


def display_account(email):
    """amy@buffurlife.app -> amy; a real email stays as it is."""
    email = email or ""
    suffix = "@" + USERNAME_DOMAIN
    return email[: -len(suffix)] if email.endswith(suffix) else email


def _auth(path, body=None, token=None, method="POST"):
    url, key = config()
    if url is None:
        raise SocialError("還沒設定 Supabase（找不到 SUPABASE_URL / SUPABASE_PUBLISHABLE_KEY）。")
    headers = {"apikey": key, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(f"{url}/auth/v1/{path}", data=data, headers=headers,
                                     method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=_ssl_context()) as r:
            raw = r.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except ValueError:
            payload = {}
        raise SocialError(_auth_message(e.code, payload))
    except (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError):
        raise SocialError("連不上伺服器，請檢查網路連線。")


def _auth_message(status, payload):
    code = payload.get("error_code") or payload.get("code") or payload.get("error") or ""
    text = str(payload.get("msg") or payload.get("message") or payload.get("error_description") or "")
    messages = {
        "invalid_credentials": "帳號或密碼不對。",
        "invalid_grant": "帳號或密碼不對。",
        "email_not_confirmed": "這個帳號還沒驗證：請先打開註冊信裡的確認連結。",
        "user_already_exists": "這個帳號已經有人用了。",
        "email_exists": "這個帳號已經有人用了。",
        "weak_password": f"密碼太簡單了（至少 {MIN_PASSWORD} 個字）。",
        "over_request_rate_limit": "操作太頻繁了，請稍後再試。",
        "over_email_send_rate_limit": "寄信太頻繁了，請稍後再試。",
        "signup_disabled": "目前不開放註冊新帳號。",
        "email_address_invalid": "這個電子郵件不能用來註冊。",
        "refresh_token_not_found": "登入已過期，請重新登入。",
        "refresh_token_already_used": "登入已過期，請重新登入。",
        "session_not_found": "登入已過期，請重新登入。",
    }
    if code in messages:
        return messages[code]
    if "already registered" in text:
        return messages["user_already_exists"]
    if "Invalid login credentials" in text:
        return messages["invalid_credentials"]
    return f"登入服務出錯（{status}）：{text}".rstrip("：")


def _session_from(reply):
    user = reply.get("user") or {}
    return {
        "access_token": reply["access_token"],
        "refresh_token": reply["refresh_token"],
        "expires_at": int(reply.get("expires_at") or time.time() + int(reply.get("expires_in", 3600))),
        "user_id": user.get("id"),
        "email": user.get("email"),
    }


def email_confirmation_required():
    url, key = config()
    if url is None:
        return True
    try:
        request = urllib.request.Request(f"{url}/auth/v1/settings", headers={"apikey": key})
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=_ssl_context()) as r:
            return not json.loads(r.read().decode("utf-8")).get("mailer_autoconfirm", False)
    except Exception:
        return True


def sign_up(account, password):
    """Create an account. Returns a session, or None when an email must be confirmed first."""
    email = account_email(account)
    if len(password or "") < MIN_PASSWORD:
        raise SocialError(f"密碼至少要 {MIN_PASSWORD} 個字。")
    if email.endswith("@" + USERNAME_DOMAIN) and email_confirmation_required():
        raise SocialError("伺服器還在要求信箱驗證，暫時無法註冊（請在 Supabase 關閉「Confirm email」）。")
    reply = _auth("signup", {"email": email, "password": password})
    if reply.get("access_token"):
        return _session_from(reply)
    identities = reply.get("identities", (reply.get("user") or {}).get("identities"))
    if identities == []:  # Supabase's way of saying "already registered" (it hides who)
        raise SocialError("這個帳號已經有人用了。")
    return None  # a confirmation email was sent


def sign_in(account, password):
    email = account_email(account)
    if not password:
        raise SocialError("請輸入密碼。")
    return _session_from(_auth("token?grant_type=password", {"email": email, "password": password}))


def sign_out(session):
    try:
        _auth("logout", token=session["access_token"])
    except SocialError:
        pass  # the tokens are forgotten on this device either way


def send_password_reset(account):
    email = account_email(account)
    if email.endswith("@" + USERNAME_DOMAIN):
        raise SocialError("用帳號名稱建立的帳號沒有信箱，無法寄重設密碼的信。")
    _auth("recover", {"email": email})


def access_token():
    """The signed-in user's access token, refreshed first if it is about to expire."""
    with _session_lock:
        session = _session["value"]
        if not session:
            return None
        if session.get("expires_at", 0) - time.time() > 60:
            return session["access_token"]
        fresh = _session_from(_auth("token?grant_type=refresh_token",
                                    {"refresh_token": session["refresh_token"]}))
        _session["value"] = fresh
        if _session["on_change"]:
            _session["on_change"](fresh)
        return fresh["access_token"]


def ensure_profile(user_id, email, name):
    """Make sure the signed-in user has a profile. Friends find it by `username`: the
    account name ("amy"), or the whole email for an email account."""
    username = display_account(email).lower()
    rows = _request("GET", "profiles", {"id": f"eq.{user_id}", "select": "username"})
    if rows:
        if rows[0].get("username") != username:
            update_profile(user_id, username=username)
        return username
    try:
        _request("POST", "profiles", body={"id": user_id, "username": username, "name": name},
                 prefer="return=minimal")
    except _Conflict:
        raise SocialError("這個帳號名稱已經被別人的好友資料用了。")
    return username


# ------------------------------------------------------------------ cloud backup

def load_cloud_data(user_id):
    """The app data saved for this account, or None if there is none yet."""
    rows = _request("GET", "user_data", {"id": f"eq.{user_id}", "select": "data"})
    return rows[0]["data"] if rows else None


def save_cloud_data(user_id, data):
    _request("POST", "user_data", {"on_conflict": "id"},
             body={"id": user_id, "data": data,
                   "updated_at": datetime.now(timezone.utc).isoformat()},
             prefer="resolution=merge-duplicates,return=minimal")


# ------------------------------------------------------------------ profiles

PROFILE_FIELDS = "id,username,name,message,milk,schedule,avatar"
_OLD_FIELDS = "id,username,name,message,milk,schedule"  # before the avatar column existed


def _profiles(query):
    """Profiles matching `query`, with the avatar if the database has that column yet."""
    try:
        return _request("GET", "profiles", dict(query, select=PROFILE_FIELDS)) or []
    except _NoAvatarColumn:
        return _request("GET", "profiles", dict(query, select=_OLD_FIELDS)) or []


def get_profile(user_id):
    rows = _profiles({"id": f"eq.{user_id}"})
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
    rows = _profiles({"id": f"in.({','.join(ids)})"})
    by_id = {row["id"]: row for row in rows}
    return [by_id[i] for i in ids if i in by_id]


def add_friend(user_id, username):
    """Add the person whose account name is `username` (both ways). Returns their profile."""
    username = (username or "").strip().lstrip("@").lower()
    if not username:
        raise SocialError("請輸入朋友的帳號名稱。")
    rows = _profiles({"username": f"eq.{username}"})
    if not rows:
        raise SocialError(f"找不到帳號「{username}」。")
    friend = rows[0]
    if friend["id"] == user_id:
        raise SocialError("這是你自己的帳號喔。")
    _request("POST", "friendships",
             body=[{"user_id": user_id, "friend_id": friend["id"]},
                   {"user_id": friend["id"], "friend_id": user_id}],
             prefer="resolution=ignore-duplicates,return=minimal")
    return friend


# ------------------------------------------------------------------ gifts (送牛奶 / 小卡片)

def send_gift(user_id, friend_id, kind, color=None, message=None):
    body = {"sender_id": user_id, "recipient_id": friend_id, "kind": kind}
    if kind == "card":
        body.update(card_color=color, message=(message or "")[:100])
    _request("POST", "gifts", body=body, prefer="return=minimal")


def unread_gifts(user_id):
    """Gifts sent to you that you haven't seen yet, oldest first, with the sender."""
    return _request("GET", "gifts", {
        "recipient_id": f"eq.{user_id}", "read_at": "is.null",
        "select": "id,kind,card_color,message,created_at,"
                  "sender:profiles!gifts_sender_id_fkey(name,username)",
        "order": "created_at.asc"}) or []


def mark_gifts_read(ids):
    if ids:
        _request("PATCH", "gifts", {"id": f"in.({','.join(str(i) for i in ids)})"},
                 body={"read_at": datetime.now(timezone.utc).isoformat()},
                 prefer="return=minimal")


# ------------------------------------------------------------------ shared schedules

def schedule_for_sharing(tasks, today=None):
    """Your fixed events (行程) that you let friends see, compact. Tasks are never shared."""
    today = today or date.today()
    lo = (today - timedelta(days=SHARE_PAST_DAYS)).isoformat()
    hi = (today + timedelta(days=SHARE_FUTURE_DAYS)).isoformat()
    items = []
    for t in tasks:
        if t.kind != "fixed" or not getattr(t, "shared", True):
            continue  # only 行程, and only the ones marked 讓好友看到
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
