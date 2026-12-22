"""Whole applications as separate processes, and the dashboard."""
import os
import signal
import subprocess
import time
import unittest

from gui import CLI, needs_display, settle, wait


def cli(*args) -> str:
    return subprocess.run([*CLI, *args], capture_output=True, text=True, check=True).stdout.strip()


def tools(tag: str) -> list[str]:
    return subprocess.run(["pgrep", "-f", f"(^|/)sleep {tag}$"],
                          capture_output=True, text=True).stdout.split()


@needs_display
class ProcessTest(unittest.TestCase):
    def setUp(self):
        # Unique per test process, so parallel runs do not see each other.
        self.tag = f"{70000 + os.getpid() % 100000}.{time.monotonic_ns() % 1000000}"

    def launch(self, app_id: str, *args) -> subprocess.Popen:
        process = subprocess.Popen([*CLI, "run", app_id, *args], stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (process.poll() is None and process.kill(), process.wait()))
        return process

    def check(self, condition):
        self.assertTrue(wait(condition, 20))

    def test_windows_and_isolation(self):
        tag_a, tag_b = self.tag + "1", self.tag + "2"
        a, b = cli("create", "A", f"sleep {tag_a}"), cli("create", "B", f"sleep {tag_b}")
        app_a, app_b = self.launch(a), self.launch(b)
        self.check(lambda: len(tools(tag_a)) == len(tools(tag_b)) == 1)
        again = self.launch(a)
        self.check(lambda: len(tools(tag_a)) == 2 and again.poll() == 0)
        action = self.launch(a, "--new-window")
        self.check(lambda: len(tools(tag_a)) == 3 and action.poll() == 0)
        cli("stop", a)
        self.check(lambda: not tools(tag_a) and app_a.poll() == 0)
        self.assertEqual(len(tools(tag_b)), 1)
        app_b.send_signal(signal.SIGKILL)
        self.check(lambda: not tools(tag_b))

    def test_single_window_and_delete(self):
        app_id = cli("create", "S", f"sleep {self.tag}", "--single-window")
        app = self.launch(app_id)
        self.check(lambda: len(tools(self.tag)) == 1)
        again = self.launch(app_id)
        self.check(lambda: again.poll() == 0)
        settle(0.5)
        self.assertEqual(len(tools(self.tag)), 1)
        cli("delete", app_id)
        self.check(lambda: app.poll() == 0 and not tools(self.tag))
        self.assertNotIn(app_id, cli("list"))

    def test_tool_that_ignores_hangup_is_killed(self):
        app_id = cli("create", "H", f"""bash -c "trap '' HUP TERM; while :; do sleep {self.tag}; done" """)
        app = self.launch(app_id)
        self.check(lambda: tools(self.tag))
        cli("stop", app_id)
        self.check(lambda: app.poll() == 0 and not tools(self.tag))

    def test_dashboard(self):
        from clidesk import builder, desktop
        from clidesk.model import AppConfig, Store
        store = Store()
        for old in store.list():
            desktop.uninstall(store, old)
        app = builder.BuilderApplication(store)
        app.register(None)
        app.hold()
        app.activate()
        window = app.get_windows()[0]
        self.assertEqual(window.stack.get_visible_child_name(), "empty")
        window.create()
        dialog = window.get_visible_dialog()
        dialog.command.set_text(f"sleep {self.tag}")
        dialog.name.set_text("Demo")
        dialog._add_env("A", "1")
        dialog._save()
        (config,) = store.list()
        self.assertEqual((config.name, config.env), ("Demo", {"A": "1"}))
        window.launch(config)
        self.check(lambda: window.rows[0].status.get_visible() and tools(self.tag))
        window.edit(config)
        self.check(lambda: window.get_visible_dialog() not in (None, dialog))
        dialog = window.get_visible_dialog()
        self.check(lambda: window.login_env is not None)
        dialog.command.set_text("no-such-tool")
        self.assertTrue(dialog.warning.get_visible())
        dialog.command.set_text(f"sleep {self.tag}")
        dialog.name.set_text("Renamed")
        dialog._save()
        self.assertEqual(window.rows[0].get_title(), "Renamed")
        window.rows[0].stop.emit("clicked")
        self.check(lambda: not window.rows[0].status.get_visible() and not tools(self.tag))
        self.assertIsNotNone(builder._texture(builder.current_icon(store, config.id)))
        window.delete(store.load(config.id))
        settle()
        window.get_visible_dialog().emit("response", "delete")
        self.assertEqual(store.list(), [])


if __name__ == "__main__":
    unittest.main()
