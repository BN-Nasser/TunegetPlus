"""Windows terminal parity: the ready-made Windows download must ship
tg.exe next to tuneget.exe, built from the same entry point, and CI
must smoke-test tg itself -- not only tuneget."""
import ast
import os
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(APP)


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


class WindowsTerminalBuild(unittest.TestCase):
    def test_build_exe_builds_tuneget_and_tg_from_same_entry(self):
        src = read(APP, "build_exe.py")
        tree = ast.parse(src)
        names = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "EXECUTABLE_NAMES"
                    for t in node.targets):
                names = ast.literal_eval(node.value)
        self.assertEqual(tuple(names), ("tuneget", "tg"))
        # One shared entry point for both names: no forked CLI.
        self.assertIn('"tuneget_app.py"', src)
        self.assertIn('"--name", name', src)

    def test_ci_smoke_tests_tg_on_windows_and_linux(self):
        ci = read(ROOT, ".github", "workflows", "ci.yml")
        self.assertIn(r".\dist\tg.exe --version", ci)
        self.assertIn(r".\dist\tg.exe doctor", ci)
        self.assertIn("./dist/tg --version", ci)

    def test_release_workflow_smoke_tests_tg(self):
        build = read(ROOT, ".github", "workflows", "build.yml")
        self.assertIn(r".\dist\tg.exe --version", build)
        self.assertIn(r".\dist\tg.exe doctor", build)
        self.assertIn("./dist/tg --version", build)

    def test_readme_documents_windows_tg(self):
        for readme in (read(ROOT, "README.md"), read(APP, "README.md")):
            self.assertIn("tg.exe", readme)
            self.assertIn("PowerShell", readme)


if __name__ == "__main__":
    unittest.main()
