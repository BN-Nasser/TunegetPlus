"""Native desktop window for Tuneget (pywebview).

Launching the app must open Tuneget's own window — title, icon, no tabs,
no address bar — not a browser page. The local server still serves the UI;
this module only hosts it in a real desktop window.

Backends: GTK/WebKit2 on Linux (Ubuntu/Snap), WebView2 on Windows,
WKWebView on macOS — all via pywebview. If pywebview or its backend is
missing, ``open_desktop_window`` returns False and the caller falls back
to the browser with a clear message, so the app never fails to open.

Snap note (the 1.6.1 blank-window bug): the Snapcraft ``gnome``
extension sets ``GTK_USE_PORTAL=1``, so GLib/WebKit ask
xdg-desktop-portal about network/proxy before loading a page. The
portal refuses sandboxed apps that do not plug ``network-status``
(``GDBus.Error:org.freedesktop.portal.Error.NotAllowed: This call is
not available inside the sandbox``) and WebKit then fails the load of
even ``http://127.0.0.1:8765`` — a blank graphite window with that
tiny error at the top. Fixes, belt and braces: the snap plugs
``network-status``, and inside a snap we also switch GIO to the dummy
proxy resolver (the window only ever loads the local UI; thumbnails
are proxied by the local server, so no system-proxy lookup is needed)
and pin ``no_proxy`` for localhost. A watchdog swaps any remaining
portal error page for a clear error screen with Retry / Open in
browser, so the window is never silently blank.
"""
import html as _html
import json
import os
import sys
import time
import urllib.request
import webbrowser

from . import APP_NAME

WINDOW_TITLE = APP_NAME
WIDTH, HEIGHT = 1180, 860
MIN_WIDTH, MIN_HEIGHT = 900, 620
BACKGROUND = "#131417"  # graphite brand colour, avoids a white flash


def icon_path():
    """Best available app icon (png), or None."""
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [
        os.path.join(here, "..", "assets", "tuneget-icon-512.png"),
        os.path.join(here, "web", "icon.svg"),
    ]
    snap = os.environ.get("SNAP")
    if snap:
        cands.insert(0, os.path.join(
            snap, "usr", "share", "icons", "hicolor", "512x512", "apps",
            "tuneget.png"))
    for c in cands:
        if os.path.isfile(c):
            return os.path.normpath(c)
    return None


def harden_snap_env(environ=None):
    """Stop WebKit/GLib portal lookups from breaking the local UI load.

    Only inside a snap (``SNAP`` set) and only on Linux. Must run
    before Gtk/WebKit initialise so the WebKit network process
    inherits it. Returns the variables actually set (for logging/tests).
    """
    env = os.environ if environ is None else environ
    applied = {}
    if not sys.platform.startswith("linux") or not env.get("SNAP"):
        return applied
    if "GIO_USE_PROXY_RESOLVER" not in env:
        env["GIO_USE_PROXY_RESOLVER"] = "dummy"
        applied["GIO_USE_PROXY_RESOLVER"] = "dummy"
    for key in ("no_proxy", "NO_PROXY"):
        parts = [p.strip() for p in env.get(key, "").split(",") if p.strip()]
        for host in ("127.0.0.1", "localhost"):
            if host not in parts:
                parts.append(host)
        value = ",".join(parts)
        if env.get(key) != value:
            env[key] = value
            applied[key] = value
    return applied


def wait_ready(url, timeout=8.0, interval=0.15):
    """True once the local server answers HTTP, else False after timeout."""
    deadline = time.time() + timeout
    while True:
        try:
            with urllib.request.urlopen(url + "/", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        if time.time() >= deadline:
            return False
        time.sleep(interval)


def _page(url, heading, body, spinner):
    """Graphite/amber splash or error page (never a blank window)."""
    spin = ('<div class="spin"></div>' if spinner else "")
    return """<!doctype html><html><head><meta charset="utf-8">
<title>%s</title><style>
body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
background:#131417;color:#f2f0ea;font-family:system-ui,sans-serif;text-align:center}
.card{max-width:460px;padding:32px}
.logo{width:72px;height:72px;margin:0 auto 18px;border-radius:18px;background:#1c1e22;
display:flex;align-items:center;justify-content:center}
.logo span{width:0;height:0;border-left:22px solid #e8a33d;
border-top:13px solid transparent;border-bottom:13px solid transparent;margin-left:5px}
h1{font-size:22px;margin:0 0 8px}p{color:#b8b4aa;line-height:1.55;margin:0 0 20px}
.spin{width:34px;height:34px;margin:6px auto 18px;border-radius:50%%;
border:3px solid #2c2f36;border-top-color:#e8a33d;animation:s 0.9s linear infinite}
@keyframes s{to{transform:rotate(360deg)}}
button{background:#e8a33d;color:#131417;border:0;border-radius:10px;
padding:11px 20px;font-size:15px;font-weight:600;cursor:pointer;margin:0 5px}
button.ghost{background:#23262c;color:#f2f0ea}
code{color:#e8a33d}
</style></head><body><div class="card">
<div class="logo"><span></span></div>%s<h1>%s</h1><p>%s</p>
<div id="actions" style="display:%s">
<button onclick="retry()">Retry</button>
<button class="ghost" onclick="browser()">Open in browser</button></div>
<p style="margin-top:18px;font-size:13px">Local address: <code>%s</code></p>
</div><script>
function retry(){if(window.pywebview&&pywebview.api)pywebview.api.retry();
else location.href=%s;}
function browser(){if(window.pywebview&&pywebview.api)pywebview.api.open_in_browser();
else location.href=%s;}
</script></body></html>""" % (
        APP_NAME, spin, heading, body,
        "none" if spinner else "block", url,
        json.dumps(url), json.dumps(url))


def loading_html(url):
    return _page(url, "Starting %s…" % APP_NAME,
                 "Preparing your downloads window.", spinner=True)


def error_html(url, detail=""):
    body = ("The local Tuneget window could not load its interface. "
            "Retry, or open Tuneget in your browser instead — your "
            "queue and settings are safe.")
    if detail:
        body += "<br><br><code>%s</code>" % _html.escape(detail)
    return _page(url, "%s could not start" % APP_NAME, body, spinner=False)


class _Api:
    """JS bridge for the splash/error page buttons."""

    def __init__(self, url):
        self.url = url
        self.window = None

    def retry(self):
        if self.window is not None:
            self.window.load_url(self.url)
        return True

    def open_in_browser(self):
        webbrowser.open(self.url)
        return True

    def pick_folder(self, initial=""):
        """Native folder picker for the Spotify base folder (and any
        save folder). Returns the chosen path, or None if cancelled /
        unavailable -- the UI then keeps its editable path field."""
        try:
            import webview
            dialog = getattr(webview, "FOLDER_DIALOG", None)
            if dialog is None:
                dialog = webview.FileDialog.FOLDER
            result = self.window.create_file_dialog(
                dialog, directory=initial or "")
            if result:
                return str(result[0])
        except Exception:
            pass
        return None


def _watchdog(window, url, checks=6, interval=2.0):
    """Swap a WebKit portal error page for our clear error screen.

    Conservative: only acts when the rendered text positively contains
    the portal/D-Bus error, never on a merely slow load.
    """
    for _ in range(checks):
        time.sleep(interval)
        try:
            text = window.evaluate_js(
                "document.body ? document.body.innerText.slice(0,300) : ''")
        except Exception:
            return
        if text and ("org.freedesktop.portal" in text
                     or "GDBus.Error" in text):
            print(f"{APP_NAME}: desktop window load blocked by the "
                  f"desktop portal ({text.strip()[:160]}); showing "
                  "retry / browser options.")
            try:
                window.load_html(error_html(url, text.strip()[:200]))
            except Exception:
                pass
            return
        if text and len(text.strip()) > 40:
            return  # real UI rendered


def log_launch_failure(detail, url=""):
    """Make a window failure visible: launch.log + desktop notification.

    Clicking the icon must never fail silently (Terminal=false hides
    stderr). Writes next to the app data and, when notify-send exists,
    shows a notification with the local address. Returns the log path
    or None. Never raises.
    """
    msg = f"{APP_NAME}: desktop window could not open: {detail}"
    if url:
        msg += f" (local address: {url})"
    print(msg)
    path = None
    try:
        from .store import data_dir
        os.makedirs(data_dir(), exist_ok=True)
        path = os.path.join(data_dir(), "launch.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        path = None
    try:
        import shutil
        import subprocess
        exe = shutil.which("notify-send")
        if exe:
            body = ("The desktop window could not open. "
                    + (f"Open {url} in your browser, or run "
                       "'tuneget.tg doctor'." if url else
                       "Run 'tuneget.tg doctor'."))
            subprocess.Popen([exe, f"{APP_NAME} could not open", body],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    except Exception:
        pass
    return path


def _load_webview():
    """Import pywebview and verify a usable backend, else raise."""
    import webview  # noqa: F401  (ImportError -> caller falls back)
    if sys.platform.startswith("linux"):
        # pywebview's GTK backend needs PyGObject + WebKit2 typelibs;
        # fail here with a clear reason instead of a half-open window.
        import gi
        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import Gtk, WebKit2  # noqa: F401
    return webview


def available():
    try:
        _load_webview()
        return True
    except Exception:
        return False


def open_desktop_window(url):
    """Show the native window for *url* and block until it closes.

    Returns True if the window ran, False if no desktop backend is
    available (caller should fall back to the browser).
    """
    if os.environ.get("TUNEGET_BROWSER") == "1":
        return False
    applied = harden_snap_env()
    if applied:
        print(f"{APP_NAME}: snap desktop hardening applied: "
              + ", ".join(sorted(applied)))
    try:
        webview = _load_webview()
    except Exception as e:
        log_launch_failure(f"backend unavailable ({e}); "
                           "opening in your browser instead", url)
        return False
    ready = wait_ready(url)
    api = _Api(url)
    create_kw = dict(
        width=WIDTH, height=HEIGHT,
        min_size=(MIN_WIDTH, MIN_HEIGHT),
        background_color=BACKGROUND,
        text_select=True,
        js_api=api,
    )
    if ready:
        window = webview.create_window(WINDOW_TITLE, url, **create_kw)
    else:
        print(f"{APP_NAME}: local server not answering yet at {url}; "
              "showing the starting screen and retrying.")
        window = webview.create_window(
            WINDOW_TITLE, html=loading_html(url), **create_kw)
    api.window = window

    def _after_start():
        if not ready:
            if wait_ready(url, timeout=30.0):
                window.load_url(url)
            else:
                print(f"{APP_NAME}: local server still not answering "
                      f"at {url}; showing retry / browser options.")
                window.load_html(error_html(url))
                return
        _watchdog(window, url)

    # private_mode must be off: the UI keeps theme/settings in
    # localStorage, which pywebview disables in private mode (the window
    # then renders blank). Persist web storage next to the app data.
    from .store import data_dir
    storage = os.path.join(data_dir(), "webview")
    os.makedirs(storage, exist_ok=True)
    kwargs = {"private_mode": False, "storage_path": storage,
              "func": _after_start}
    icon = icon_path()
    if icon:
        kwargs["icon"] = icon
    try:
        webview.start(**kwargs)
    except TypeError:  # older pywebview without icon=/storage_path=/func=
        try:
            webview.start(private_mode=False)
        except Exception as e:
            log_launch_failure(str(e), url)
            return False
    except Exception as e:
        # A backend crash after create_window must not die silently
        # behind Terminal=false; caller falls back to the browser.
        log_launch_failure(str(e), url)
        return False
    return True
