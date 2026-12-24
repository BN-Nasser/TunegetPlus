"""Native desktop window for Tuneget (pywebview).

Launching the app must open Tuneget's own window — title, icon, no tabs,
no address bar — not a browser page. The local server still serves the UI;
this module only hosts it in a real desktop window.

Backends: GTK/WebKit2 on Linux (Ubuntu/Snap), WebView2 on Windows,
WKWebView on macOS — all via pywebview. If pywebview or its backend is
missing, ``open_desktop_window`` returns False and the caller falls back
to the browser with a clear message, so the app never fails to open.
"""
import os
import sys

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
    try:
        webview = _load_webview()
    except Exception as e:
        print(f"{APP_NAME}: desktop window unavailable ({e}); "
              "opening in your browser instead.")
        return False
    webview.create_window(
        WINDOW_TITLE, url,
        width=WIDTH, height=HEIGHT,
        min_size=(MIN_WIDTH, MIN_HEIGHT),
        background_color=BACKGROUND,
        text_select=True,
    )
    # private_mode must be off: the UI keeps theme/settings in
    # localStorage, which pywebview disables in private mode (the window
    # then renders blank). Persist web storage next to the app data.
    from .store import data_dir
    storage = os.path.join(data_dir(), "webview")
    os.makedirs(storage, exist_ok=True)
    kwargs = {"private_mode": False, "storage_path": storage}
    icon = icon_path()
    if icon:
        kwargs["icon"] = icon
    try:
        webview.start(**kwargs)
    except TypeError:  # older pywebview without icon=/storage_path=
        webview.start(private_mode=False)
    return True
