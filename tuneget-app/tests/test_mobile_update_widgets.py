"""1.7.6 mobile: in-app APK update, notification, widget wiring.

Static verification (no Android device here): manifest receivers and
permissions, widget resources, plugin methods, deep-link routes, and
the web update sheet must all line up. Real-device behaviour is
labelled NOT RUN in the release report.
"""
import os
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
M = os.path.join(ROOT, "mobile")
NS = {"a": "http://schemas.android.com/apk/res/android"}


def read(*parts):
    with open(os.path.join(M, *parts), encoding="utf-8") as f:
        return f.read()


class TestMobileUpdate(unittest.TestCase):
    def test_manifest(self):
        tree = ET.parse(os.path.join(
            M, "android/app/src/main/AndroidManifest.xml"))
        root = tree.getroot()
        perms = {e.get("{%s}name" % NS["a"])
                 for e in root.findall("uses-permission")}
        self.assertIn("android.permission.REQUEST_INSTALL_PACKAGES", perms)
        self.assertIn("android.permission.POST_NOTIFICATIONS", perms)
        self.assertIn("android.permission.RECEIVE_BOOT_COMPLETED", perms)
        receivers = {e.get("{%s}name" % NS["a"])
                     for e in root.iter("receiver")}
        self.assertIn(".TunegetWidgetProvider", receivers)
        self.assertIn(".UpdateCheckReceiver", receivers)
        manifest = read("android/app/src/main/AndroidManifest.xml")
        self.assertIn("android.appwidget.action.APPWIDGET_UPDATE", manifest)
        self.assertIn("@xml/widget_tuneget_info", manifest)
        self.assertIn("BOOT_COMPLETED", manifest)

    def test_widget_resources(self):
        for rel in ("android/app/src/main/res/layout/widget_tuneget.xml",
                    "android/app/src/main/res/xml/widget_tuneget_info.xml",
                    "android/app/src/main/res/drawable/widget_bg.xml",
                    "android/app/src/main/res/drawable/widget_btn.xml"):
            ET.parse(os.path.join(M, rel))  # well-formed XML
        layout = read("android/app/src/main/res/layout/widget_tuneget.xml")
        for wid in ("widget_paste", "widget_search", "widget_queue",
                    "widget_status"):
            self.assertIn(wid, layout)
        self.assertIn("#E8A33D", read(
            "android/app/src/main/res/drawable/widget_btn.xml"))
        provider = read("android/app/src/main/java/com/bnnasser/tuneget/"
                        "TunegetWidgetProvider.java")
        for route in ("tuneget://paste", "tuneget://search",
                      "tuneget://queue"):
            self.assertIn(route, provider)

    def test_plugin_methods(self):
        plugin = read("android/app/src/main/java/com/bnnasser/tuneget/"
                      "TunegetPlugin.java")
        for m in ("getAppInfo", "setUpdateSettings", "notifyUpdate",
                  "downloadUpdate", "cancelUpdateDownload",
                  "installUpdate", "setWidgetStatus",
                  "canRequestPackageInstalls",
                  "ACTION_MANAGE_UNKNOWN_APP_SOURCES",
                  "application/vnd.android.package-archive",
                  "updateProgress"):
            self.assertIn(m, plugin)
        paths = read("android/app/src/main/res/xml/file_paths.xml")
        self.assertIn('path="updates/"', paths)

    def test_notifier_and_receiver(self):
        notifier = read("android/app/src/main/java/com/bnnasser/tuneget/"
                        "UpdateNotifier.java")
        self.assertIn("tuneget://update", notifier)
        self.assertIn("setInexactRepeating", notifier)
        receiver = read("android/app/src/main/java/com/bnnasser/tuneget/"
                        "UpdateCheckReceiver.java")
        self.assertIn("releases/latest", receiver)
        self.assertIn("pickApkIndex", receiver)

    def test_web_update_sheet(self):
        html = read("www/index.html")
        for needle in ("checkAppUpdate", "openUpdateSheet", "updDownload",
                       "updInstall", "handleRoute", "appUpdateCard",
                       "releases/latest", "1.7.6"):
            self.assertIn(needle, html)

    def test_versions_aligned(self):
        gradle = read("android/app/build.gradle")
        self.assertIn('versionName "1.7.6"', gradle)
        self.assertIn("versionCode 176", gradle)


if __name__ == "__main__":
    unittest.main()
