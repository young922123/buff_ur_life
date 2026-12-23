"""Windows: 輕日常 lives on in the system tray, and reminds you with Windows notifications.

* Closing the window (✕) hides it; the app keeps running behind its tray icon, so
  reminders still come. Click the icon (or a notification) to open the window again;
  right-click for 打開 / 結束. File › Exit quits too.
* notify() shows a real Windows notification (a tray icon's "balloon" is shown as one
  since Windows 10).
* Only one copy runs per data file: starting the app again while it sits in the tray
  brings that one's window back (two copies would overwrite each other's data).
"""

import ctypes
import hashlib
import sys

TITLE_MAX, TEXT_MAX = 63, 255  # Windows' limits for a tray notification
ERROR_ALREADY_EXISTS = 183


def supported(app):
    return type(app._impl).__module__.startswith("toga_winforms")


def _clip(text, limit):
    return text if len(text) <= limit else text[: limit - 1] + "…"


class SingleInstance:
    """The first copy holds a named event; a later one signals it (see `first`)."""

    def __init__(self, data_path):
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel32.CreateEventW.restype = ctypes.c_void_p
        key = hashlib.sha1(str(data_path).lower().encode("utf-8")).hexdigest()[:16]
        self.handle = ctypes.c_void_p(
            self.kernel32.CreateEventW(None, False, False, f"buff_ur_life-{key}"))
        self.first = ctypes.get_last_error() != ERROR_ALREADY_EXISTS

    def signal(self):
        """Second copy: ask the first one to show its window (and let it come to the front)."""
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
        self.kernel32.SetEvent(self.handle)

    def signalled(self):
        """First copy: has another one been started since the last call?"""
        return self.kernel32.WaitForSingleObject(self.handle, 0) == 0


class Tray:
    def __init__(self, app, on_hide, on_show):
        """on_hide() / on_show(): the window went to / came back from the tray."""
        import System.Windows.Forms as WinForms

        self.app, self.on_hide, self.on_show = app, on_hide, on_show
        self.WinForms = WinForms
        self.form = app.main_window._impl.native
        self.icon = WinForms.NotifyIcon()
        self.icon.Icon = app.icon._impl.native
        self.icon.Text = "輕日常"
        menu = WinForms.ContextMenuStrip()
        menu.Items.Add("打開輕日常").Click += lambda *a: self.show_window()
        menu.Items.Add("結束").Click += lambda *a: app.request_exit()
        self.icon.ContextMenuStrip = menu
        self.icon.MouseClick += self._clicked
        self.icon.BalloonTipClicked += lambda *a: self.show_window()
        self.icon.Visible = True
        app.main_window.on_close = self._window_closing
        self.form.FormClosing += self._form_closing  # after Toga's own handler

    def _clicked(self, sender, event):
        if event.Button == self.WinForms.MouseButtons.Left:
            self.show_window()

    def _window_closing(self, window, **kwargs):
        self.hide_window()
        return False  # don't close: the app goes on in the tray

    def _form_closing(self, sender, event):
        # Toga cancels every close; that would keep Windows from shutting down.
        if event.CloseReason == self.WinForms.CloseReason.WindowsShutDown:
            event.Cancel = False
            self.app.exit()

    def hide_window(self):
        self.on_hide()
        self.form.Hide()

    def show_window(self):
        self.form.Show()
        if self.form.WindowState == self.WinForms.FormWindowState.Minimized:
            self.form.WindowState = self.WinForms.FormWindowState.Normal
        self.form.Activate()
        self.on_show()

    def notify(self, title, text):
        no_icon = getattr(self.WinForms.ToolTipIcon, "None")  # `None` is a Python keyword
        self.icon.ShowBalloonTip(10000, _clip(title, TITLE_MAX), _clip(text, TEXT_MAX), no_icon)

    def remove(self):
        """Take the icon away (else a dead one stays until the mouse passes over it)."""
        self.icon.Visible = False
        self.icon.Dispose()


def quit_second_copy():
    sys.stdout.flush()
    import os

    os._exit(0)  # nothing has been loaded or written yet
