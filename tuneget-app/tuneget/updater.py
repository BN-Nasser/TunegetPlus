"""Dependency update notifications, in-app and on the desktop.

Honest platform behaviour:
- While Tuneget is open, a periodic thread checks at the configured
  interval (default daily) and the UI shows a banner + sidebar badge.
- Outside Snap on Linux, a systemd *user* timer runs
  ``tg deps check-notify`` even when Tuneget is closed; macOS uses a
  LaunchAgent, Windows a Task Scheduler task. Clicking the desktop
  notification opens Tuneget at Settings > Dependencies (and starts
  the update when auto-update is off).
- Inside strict Snap there is no user-session background service we
  can register from the sandbox (snap daemons run as root in the
  system session, with no desktop notification access and root-owned
  data), so checks run on launch and while the window is open. The
  Settings UI says this plainly instead of pretending.
"""
import os
import plistlib
import shutil
import subprocess
import sys
import threading
import time

from . import APP_NAME, deps, update as app_update

NAMES = {"ffmpeg": "ffmpeg", "yt_dlp": "yt-dlp",
         "spotdl": "spotdl", "rich": "rich"}
_started = False


def is_snap():
    return bool(os.environ.get("SNAP") or os.environ.get("SNAP_USER_DATA"))


def checker_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "deps", "check-notify"]
    return [sys.executable, "-m", "tuneget", "deps", "check-notify"]


def _package_parent():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def available_updates(check_result):
    # Only copies that are actually installed: a missing dependency is
    # a first-run/install matter, not an "update available" notice.
    out = []
    for k in NAMES:
        x = (check_result or {}).get(k) or {}
        if x.get("update_available") and (x.get("installed")
                                          or x.get("current_version")):
            out.append(NAMES[k])
    return out


def _signature(names, result):
    parts = []
    for k in NAMES:
        if NAMES[k] in names:
            x = (result or {}).get(k) or {}
            parts.append("%s=%s" % (k, x.get("latest")
                                    or x.get("latest_version")
                                    or x.get("latest_tag") or "?"))
    return ",".join(sorted(parts))


def check_and_notify(force=False, notify=True, busy=None):
    """Check (respecting the interval unless forced); update if
    auto-update is on; desktop-notify about what is new. Returns a
    summary dict. Never raises for network failures."""
    st = deps.load_state()
    interval = deps.check_interval_seconds(st)
    if not force:
        if not interval:
            return {"skipped": "checks-off"}
        if time.time() - (st.get("last_check") or 0) < interval:
            return {"skipped": "not-due",
                    "next_in": int(interval - (time.time()
                                                - (st.get("last_check")
                                                   or 0)))}
    auto = st.get("auto_update") is not False and bool(st.get("consent"))
    updated, result = [], None
    if auto:
        r = deps.update_all(busy=busy, auto=True, background=True)
        result = r.get("checked") or {}
        for k, v in (r.get("updated") or {}).items():
            if isinstance(v, dict) and not v.get("skipped"):
                updated.append(NAMES.get(k, k))
        errors = r.get("errors") or {}
    else:
        result = deps.check_updates(background=True)
        errors = {k: v["error"] for k, v in result.items()
                  if isinstance(v, dict) and v.get("error")}
    avail = [] if updated else available_updates(result)
    summary = {"checked_at": time.time(), "updated": updated,
               "available": avail, "errors": errors}
    deps._update_state(last_update_summary={
        "checked_at": summary["checked_at"], "updated": updated,
        "available": avail})
    if notify and st.get("notify_updates") is not False and \
            (updated or avail):
        sig = _signature(updated or avail, result) + \
            ("|done" if updated else "|avail")
        if force or sig != st.get("notified_signature"):
            deps._update_state(notified_signature=sig)
            if updated:
                title = "%s dependencies updated" % APP_NAME
                body = ("%s updated in the background. "
                        "Open Settings > Dependencies for details."
                        % ", ".join(updated))
            else:
                title = "%s dependency update available" % APP_NAME
                body = ("%s can be updated. Click to open "
                        "Settings > Dependencies and update."
                        % ", ".join(avail))
            summary["notified"] = desktop_notify(
                title, body, start_update=bool(avail))
    return summary


def open_settings_ui(start_update=False):
    """Open Tuneget at Settings > Dependencies (existing server if
    one is already running, otherwise a fresh window)."""
    import urllib.request
    frag = "#tab=settings&settings=dependencies" + \
        ("&update=1" if start_update else "")
    for port in (8765,):
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/api/config" % port,
                    timeout=2) as r:
                if r.status == 200:
                    from .desktop import open_desktop_window
                    if open_desktop_window(
                            "http://127.0.0.1:%d/%s" % (port, frag)):
                        return True
        except Exception:
            pass
    cmd = ([sys.executable] if getattr(sys, "frozen", False)
           else [sys.executable, "-m", "tuneget"])
    cmd += ["ui", "--tab", "settings", "--settings-tab", "dependencies"]
    if start_update:
        cmd.append("--update-deps")
    env = dict(os.environ)
    parent = _package_parent()
    if parent not in env.get("PYTHONPATH", ""):
        env["PYTHONPATH"] = parent + os.pathsep + env.get("PYTHONPATH", "")
    try:
        subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except Exception:
        return False


def open_app_update_ui():
    """Open Tuneget at Settings > Updates with the update card shown."""
    import urllib.request
    frag = app_update.deep_link_fragment()
    for port in (8765,):
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/api/config" % port,
                    timeout=2) as r:
                if r.status == 200:
                    from .desktop import open_desktop_window
                    if open_desktop_window(
                            "http://127.0.0.1:%d/%s" % (port, frag)):
                        return True
        except Exception:
            pass
    cmd = ([sys.executable] if getattr(sys, "frozen", False)
           else [sys.executable, "-m", "tuneget"])
    cmd += ["ui", "--tab", "settings", "--settings-tab", "updates",
            "--app-update"]
    env = dict(os.environ)
    parent = _package_parent()
    if parent not in env.get("PYTHONPATH", ""):
        env["PYTHONPATH"] = parent + os.pathsep + env.get("PYTHONPATH", "")
    try:
        subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except Exception:
        return False


def check_app_and_notify(force=False, notify=True):
    """App update (not dependencies): check when due; desktop-notify
    once per new version; clicking opens Settings > Updates.
    Silent offline. Returns the check result."""
    try:
        r = app_update.check(force=force)
    except Exception:
        return {"available": False, "ok": False}
    s = app_update.settings()
    if notify and s["notify"] and app_update.should_prompt(r) and \
            (force or s["notified_version"] != r.get("latest")):
        app_update._save(app_notified_version=r.get("latest") or "")
        size = r.get("size") or 0
        size_txt = (" (%.1f MB)" % (size / 1e6)) if size else ""
        r["notified"] = desktop_notify(
            "%s update available" % APP_NAME,
            "Tuneget %s is ready%s. Click to open the update screen "
            "and update inside the app." % (r.get("latest"), size_txt),
            target="app")
    return r


def desktop_notify(title, body, start_update=False, target="deps"):
    """Desktop notification; clicking it opens Settings > Dependencies.

    Linux: freedesktop Notifications over D-Bus (Gio, present in the
    Snap GNOME platform) with an action, falling back to notify-send.
    macOS: osascript (no click action). Windows: toast via PowerShell
    (no click action). Returns True if a notification was shown."""
    if sys.platform.startswith("linux"):
        if _notify_dbus(title, body, start_update, target):
            return True
        exe = shutil.which("notify-send")
        if exe:
            try:
                r = subprocess.run(
                    [exe, "-a", APP_NAME, "--wait",
                     "--action=open=" + ("Open update" if target == "app"
                                         else "Open Settings"),
                     title, body],
                    capture_output=True, text=True, timeout=600)
                if "open" in (r.stdout or ""):
                    if target == "app":
                        open_app_update_ui()
                    else:
                        open_settings_ui(start_update)
                return True
            except Exception:
                try:
                    subprocess.Popen([exe, "-a", APP_NAME, title, body])
                    return True
                except Exception:
                    return False
        return False
    if sys.platform == "darwin":
        try:
            subprocess.run(["osascript", "-e",
                            'display notification %r with title %r'
                            % (body, title)], timeout=30)
            return True
        except Exception:
            return False
    if sys.platform.startswith("win"):
        try:
            ps = ("[Windows.UI.Notifications.ToastNotificationManager,"
                  "Windows.UI.Notifications,ContentType=WindowsRuntime]"
                  " > $null; $t=[Windows.UI.Notifications."
                  "ToastNotificationManager]::GetTemplateContent("
                  "[Windows.UI.Notifications.ToastTemplateType]::"
                  "ToastText02); $x=$t.GetElementsByTagName('text');"
                  "$x.Item(0).AppendChild($t.CreateTextNode('%s'))"
                  " > $null; $x.Item(1).AppendChild("
                  "$t.CreateTextNode('%s')) > $null;"
                  "[Windows.UI.Notifications.ToastNotificationManager]"
                  "::CreateToastNotifier('Tuneget').Show("
                  "[Windows.UI.Notifications.ToastNotification]::new($t))"
                  % (title.replace("'", "''"), body.replace("'", "''")))
            subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           timeout=30)
            return True
        except Exception:
            return False
    return False


def _notify_dbus(title, body, start_update, target="deps"):
    try:
        import gi
        from gi.repository import Gio, GLib
    except Exception:
        return False
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        proxy = Gio.DBusProxy.new_sync(
            bus, Gio.DBusProxyFlags.NONE, None,
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications", None)
        result = proxy.call_sync(
            "Notify",
            GLib.Variant("(susssasa{sv}i)",
                         (APP_NAME, 0, "tuneget", title, body,
                          ["open", "Open update" if target == "app"
                           else "Open Settings"], {}, 0)),
            Gio.DBusCallFlags.NONE, 5000, None)
        nid = result.unpack()[0]
    except Exception:
        return False
    # Wait briefly for a click; the checker is a short-lived process.
    loop = GLib.MainLoop()
    clicked = []

    def on_signal(_proxy, _sender, signal, params):
        if signal == "ActionInvoked":
            got_id, action = params.unpack()
            if got_id == nid and action == "open":
                clicked.append(True)
                loop.quit()
        elif signal == "NotificationClosed":
            if params.unpack()[0] == nid:
                loop.quit()

    proxy.connect("g-signal", on_signal)
    GLib.timeout_add_seconds(180, lambda: (loop.quit(), False)[1])
    try:
        loop.run()
    except Exception:
        pass
    if clicked:
        if target == "app":
            open_app_update_ui()
        else:
            open_settings_ui(start_update)
    return True


# ----------------------------------------------------------------------
# Background checker registration (even when the app is closed)
# ----------------------------------------------------------------------
def checker_status():
    st = deps.load_state()
    if is_snap():
        return {"method": "snap", "installed": False,
                "detail": "Strict Snap cannot register a user-session "
                          "background service, so Tuneget checks on "
                          "launch and while the window is open. "
                          "Outside Snap a system timer checks even "
                          "when Tuneget is closed."}
    saved = st.get("background_checker_status") or {}
    return {"method": saved.get("method"),
            "installed": bool(saved.get("installed")),
            "detail": saved.get("detail") or
            "Background checker not registered yet; it registers "
            "automatically after dependency consent, or enable it "
            "in Settings > Dependencies."}


def install_background_checker(interval_hours=None):
    hours = interval_hours or deps.check_interval_hours() or 24
    if is_snap():
        status = checker_status()
        deps._update_state(background_checker_status=status)
        return status
    try:
        if sys.platform.startswith("linux"):
            status = _install_systemd_timer(hours)
        elif sys.platform == "darwin":
            status = _install_launch_agent(hours)
        elif sys.platform.startswith("win"):
            status = _install_scheduled_task(hours)
        else:
            status = {"method": "none", "installed": False,
                      "detail": "No background timer on this platform; "
                                "checks run while Tuneget is open."}
    except Exception as e:
        status = {"method": "error", "installed": False,
                  "detail": "Could not register the background checker: "
                            "%s. Checks still run while Tuneget is open."
                            % e}
    deps._update_state(background_checker_status=status)
    return status


def _install_systemd_timer(hours):
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser(
        "~/.config")
    unit_dir = os.path.join(base, "systemd", "user")
    os.makedirs(unit_dir, exist_ok=True)
    cmd = " ".join('"%s"' % c if " " in c else c
                   for c in checker_command())
    service = ("[Unit]\nDescription=Tuneget update check (app + dependencies)\n\n"
               "[Service]\nType=oneshot\n"
               "Environment=PYTHONPATH=%s\nExecStart=%s\n"
               % (_package_parent(), cmd))
    timer = ("[Unit]\nDescription=Check Tuneget updates "
             "periodically\n\n[Timer]\nOnBootSec=5min\n"
             "OnUnitActiveSec=%dh\nPersistent=true\n\n"
             "[Install]\nWantedBy=timers.target\n" % hours)
    with open(os.path.join(unit_dir, "tuneget-deps-check.service"),
              "w") as f:
        f.write(service)
    with open(os.path.join(unit_dir, "tuneget-deps-check.timer"),
              "w") as f:
        f.write(timer)
    exe = shutil.which("systemctl")
    if not exe:
        return {"method": "systemd-user-timer", "installed": False,
                "detail": "Timer files written to %s but systemctl was "
                          "not found." % unit_dir}
    subprocess.run([exe, "--user", "daemon-reload"], timeout=30,
                   capture_output=True)
    r = subprocess.run([exe, "--user", "enable", "--now",
                        "tuneget-deps-check.timer"], timeout=30,
                       capture_output=True, text=True)
    if r.returncode != 0:
        return {"method": "systemd-user-timer", "installed": False,
                "detail": "Timer written but enabling failed: %s"
                          % (r.stderr or r.stdout or "")[:300]}
    return {"method": "systemd-user-timer", "installed": True,
            "detail": "systemd user timer checks every %d h, even when "
                      "Tuneget is closed." % hours}


def _install_launch_agent(hours):
    folder = os.path.expanduser("~/Library/LaunchAgents")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "app.tuneget.deps-check.plist")
    data = {"Label": "app.tuneget.deps-check",
            "ProgramArguments": checker_command(),
            "EnvironmentVariables": {"PYTHONPATH": _package_parent()},
            "StartInterval": int(hours) * 3600, "RunAtLoad": False}
    with open(path, "wb") as f:
        plistlib.dump(data, f)
    subprocess.run(["launchctl", "unload", path], capture_output=True)
    r = subprocess.run(["launchctl", "load", path], capture_output=True,
                       text=True)
    return {"method": "launch-agent", "installed": r.returncode == 0,
            "detail": "LaunchAgent checks every %d h, even when Tuneget "
                      "is closed." % hours}


def _install_scheduled_task(hours):
    cmd = " ".join('"%s"' % c for c in checker_command())
    if hours >= 24:
        sched = ["/SC", "DAILY", "/MO", str(max(1, hours // 24))]
    else:
        sched = ["/SC", "HOURLY", "/MO", str(hours)]
    r = subprocess.run(["schtasks", "/Create", "/TN",
                        "TunegetDepsCheck", "/TR", cmd, "/F"] + sched,
                       capture_output=True, text=True, timeout=60)
    return {"method": "task-scheduler", "installed": r.returncode == 0,
            "detail": "Task Scheduler checks every %d h, even when "
                      "Tuneget is closed." % hours}


def remove_background_checker():
    try:
        if sys.platform.startswith("linux") and not is_snap():
            exe = shutil.which("systemctl")
            if exe:
                subprocess.run([exe, "--user", "disable", "--now",
                                "tuneget-deps-check.timer"],
                               capture_output=True, timeout=30)
        elif sys.platform == "darwin":
            path = os.path.expanduser(
                "~/Library/LaunchAgents/app.tuneget.deps-check.plist")
            subprocess.run(["launchctl", "unload", path],
                           capture_output=True)
            if os.path.exists(path):
                os.remove(path)
        elif sys.platform.startswith("win"):
            subprocess.run(["schtasks", "/Delete", "/TN",
                            "TunegetDepsCheck", "/F"],
                           capture_output=True, timeout=60)
    except Exception:
        pass
    status = {"method": None, "installed": False,
              "detail": "Background checker off; checks run while "
                        "Tuneget is open."}
    deps._update_state(background_checker_status=status)
    return status


def start_periodic(busy=None):
    """While the app is open: check when due, notify, and make sure
    the closed-app checker is registered if the user enabled it."""
    global _started
    if _started:
        return None
    _started = True

    def work():
        st = deps.load_state()
        if st.get("background_checker") is not False and \
                st.get("consent") and not is_snap() and \
                not (st.get("background_checker_status") or {}).get(
                    "installed"):
            install_background_checker()
        while True:
            try:
                check_app_and_notify()
            except Exception:
                pass  # offline / no release yet: stay silent
            try:
                if deps.load_state().get("consent"):
                    check_and_notify(busy=busy)
            except Exception:
                pass  # current copies keep working
            time.sleep(900)

    t = threading.Thread(target=work, daemon=True,
                         name="deps-update-notifier")
    t.start()
    return t
