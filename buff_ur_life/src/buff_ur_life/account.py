"""帳號: signing in / up / out, and the cloud backup of the app's data.

Signed in, everything the app saves (tasks, moods, the jar, settings -- not the Claude API
key) is also backed up to the account (Supabase table user_data), a few seconds after
it changes. Which copy wins:

* signing in on a device whose data was made without an account: the account's backup,
  with the device's tasks and jar memories added to it (nothing is lost);
* signing in on a device holding *another* account's data: the account's backup, or a
  fresh start if it has none (the other account's data stays in its own backup);
* starting the app signed in: this device's data if it changed since the last upload
  (e.g. offline), otherwise the backup (it may have changed on another device).

Signed out (略過), the app works as before, only on this device.
"""

import asyncio

from . import social

BACKUP_DELAY = 3.0  # s after a change before the backup is uploaded


class Account:
    def __init__(self, app):
        self.app = app
        self.uploading = False
        self.store = app.store
        self.store.on_save = self.changed
        social.use_session(self.store.settings.get("auth"), self._refreshed)

    # ---- state

    @property
    def session(self):
        return self.store.settings.get("auth")

    @property
    def signed_in(self):
        return bool(self.session)

    @property
    def name(self):
        """What to show as the signed-in account (user name or email)."""
        return social.display_account((self.session or {}).get("email"))

    def _refreshed(self, session):
        """A token refresh (on a background thread): keep the new tokens."""
        def keep():
            if self.store.settings.get("auth"):
                self.store.settings["auth"] = session
                self._save_quietly()
        self.app.loop.call_soon_threadsafe(keep)

    def _save_quietly(self):
        on_save, self.store.on_save = self.store.on_save, None
        try:
            self.store.save()
        finally:
            self.store.on_save = on_save

    async def run(self, func, *args):
        return await asyncio.get_running_loop().run_in_executor(None, lambda: func(*args))

    # ---- signing in / up / out

    async def sign_in(self, account, password):
        session = await self.run(social.sign_in, account, password)
        await self._start_session(session)

    async def sign_up(self, account, password):
        """True when signed in; False when the account waits for email confirmation."""
        session = await self.run(social.sign_up, account, password)
        if session is None:
            return False
        await self._start_session(session, new_account=True)
        return True

    async def reset_password(self, account):
        await self.run(social.send_password_reset, account)

    async def sign_out(self):
        session = self.session
        if session:
            await self.upload()  # the last changes go to the backup first
            await self.run(social.sign_out, session)
        self.store.settings["auth"] = None
        social.use_session(None)
        self._save_quietly()

    async def _start_session(self, session, new_account=False):
        s = self.store.settings
        social.use_session(session, self._refreshed)
        user_id = session["user_id"]
        owner = s.get("data_owner")
        backup = None if new_account else await self.run(social.load_cloud_data, user_id)
        if backup:
            if owner is None:  # data made without an account: keep it, added to the backup
                self._restore_merging(backup)
            else:
                self.store.restore_cloud_data(backup)
        fresh = new_account and owner not in (None, user_id)
        if not backup and owner not in (None, user_id):  # another account's data: start fresh
            self.store.clear_data()
            fresh = True
        s = self.store.settings
        s["auth"], s["data_owner"], s["login_skipped"] = session, user_id, False
        if fresh or not s.get("user_name") or s.get("user_name") == "@buffurlife":
            s["user_name"] = "@" + social.display_account(session.get("email")).split("@")[0]
        try:
            await self.run(social.ensure_profile, user_id, session.get("email"), s["user_name"])
            s["profile_for"] = user_id
            await self._sync_avatar(user_id)
        except social.SocialError:
            pass  # the 好友 page retries and shows the problem
        s["cloud_dirty"] = True
        self._save_quietly()
        await self.upload()

    async def _sync_avatar(self, user_id):
        """大頭貼: the profile's icon comes to this device; or, if the profile has none
        yet, this device's icon goes up to it."""
        from . import avatar

        profile = await self.run(social.get_profile, user_id)
        stored = avatar.from_text((profile or {}).get("avatar"))
        if stored:
            self.app.save_avatar(stored)
            return
        path = self.store.settings.get("avatar")
        if path:
            from pathlib import Path

            try:
                png = await self.run(avatar.round_icon, Path(path).read_bytes())
                await self.run(lambda: social.update_profile(user_id, avatar=avatar.to_text(png)))
            except (OSError, ValueError):
                pass

    def _restore_merging(self, backup):
        local_tasks = list(self.store.tasks)
        local_jar = list(self.store.jar)
        self.store.restore_cloud_data(backup)
        ids = {t.id for t in self.store.tasks}
        self.store.tasks += [t for t in local_tasks if t.id not in ids]
        seen = {(m.get("day"), m.get("text")) for m in self.store.jar}
        self.store.jar += [m for m in local_jar if (m.get("day"), m.get("text")) not in seen]

    # ---- the backup

    def changed(self):
        """Store.save hook: something changed; back it up a little later."""
        if not self.signed_in:
            return
        if not self.store.settings.get("cloud_dirty"):
            self.store.settings["cloud_dirty"] = True
            self._save_quietly()
        self.app.debounce("backup", BACKUP_DELAY, lambda: asyncio.ensure_future(self.upload()))

    async def upload(self):
        if not self.signed_in or self.uploading:
            return
        self.uploading = True
        try:
            await self.run(social.save_cloud_data, self.session["user_id"],
                           self.store.cloud_data())
            self.store.settings["cloud_dirty"] = False
            self._save_quietly()
        except social.SocialError:
            pass  # stays dirty: uploaded next time something changes or the app starts
        finally:
            self.uploading = False

    async def sync_at_start(self):
        """App start, signed in: upload what changed here, else take the newest backup.
        Returns True if the data was replaced (the pages need rebuilding)."""
        if not self.signed_in:
            return False
        if self.store.settings.get("cloud_dirty"):
            await self.upload()
            return False
        try:
            backup = await self.run(social.load_cloud_data, self.session["user_id"])
        except social.SocialError:
            return False
        if not backup or backup == self.store.cloud_data():
            return False
        self.store.restore_cloud_data(backup)
        self._save_quietly()
        return True
