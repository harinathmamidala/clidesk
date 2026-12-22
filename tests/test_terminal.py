"""Terminal windows, driven inside this process."""
import os
import unittest

from gui import needs_display, settle, wait


@needs_display
class TerminalTest(unittest.TestCase):
    def open(self, **values):
        from clidesk import desktop, runner
        from clidesk.model import AppConfig, Store
        self.store = Store()
        config = AppConfig(**{"name": "T", "command": "bash --norc", **values})
        desktop.install(self.store, config)
        app = runner.CliApplication(self.store, config)
        app.register(None)
        app.hold()
        app.activate()
        self.addCleanup(lambda: (app.close_all(True), wait(lambda: not app.get_windows())))
        window = app.get_windows()[0]
        return app, window, window.sessions()[0]

    def text(self, session) -> str:
        from clidesk.runner import Vte
        return session.terminal.get_text_format(Vte.Format.TEXT) or ""

    def check(self, condition, timeout=10.0):
        self.assertTrue(wait(condition, timeout))

    def test_input_directory_and_environment(self):
        os.environ["KONSOLE_VERSION"] = "9"
        _, _, session = self.open(cwd="/usr", env={"FOO": "b r"})
        self.check(lambda: session.running)
        session.terminal.feed_child(
            b'echo "[$PWD|$FOO|$TERM|$COLORTERM|$KONSOLE_VERSION|$(tty | cut -c1-8)]"\n')
        self.check(lambda: "[/usr|b r|xterm-256color|truecolor||/dev/pts]" in self.text(session))

    def test_resize_reaches_tool_and_is_remembered(self):
        app, window, session = self.open()
        self.check(lambda: session.running)

        def reported():
            size = f"S:{session.terminal.get_row_count()} {session.terminal.get_column_count()}:"
            session.terminal.feed_child(b'clear; echo "S:$(stty size):"\n')
            self.check(lambda: size in self.text(session))
            return size

        before = reported()
        window.set_default_size(700, 400)
        settle()
        self.assertNotEqual(reported(), before)
        window.close()
        self.check(lambda: not app.get_windows())
        self.assertEqual(self.store.load_state(app.config.id)["width"], 700)

    def test_title_from_tool(self):
        _, window, session = self.open()
        self.check(lambda: session.running)
        session.terminal.feed_child(b"printf '\\033]0;Hello\\007'; sleep 3\n")
        self.check(lambda: window.get_title() == "Hello — T")

    def test_tabs(self):
        app, window, first = self.open(tabs=True)
        self.check(lambda: first.running)
        window.add_session()
        self.check(lambda: len(window.sessions()) == 2 and window.sessions()[1].running)
        window._close_tab()
        self.check(lambda: len(window.sessions()) == 1)
        self.assertTrue(first.running)
        window._close_tab()
        self.check(lambda: not app.get_windows() and not first.running)

    def test_clean_exit_closes_window(self):
        app, _, session = self.open(command="sleep 1.3")
        self.check(lambda: session.running)
        self.check(lambda: not app.get_windows())

    def test_instant_exit_stays_visible_and_restarts(self):
        _, _, session = self.open(command="true")
        self.check(session.banner.get_revealed)
        session.config.command = "sleep 60"
        session.start()
        self.check(lambda: session.running and not session.banner.get_revealed())

    def test_failures_are_explained(self):
        for command, message in (('bash -c "kill -SEGV $$"', "T crashed (SIGSEGV)"),
                                 ('sh -c "exit 3"', "T exited with status 3"),
                                 ("no-such-tool", "Command not found: no-such-tool")):
            with self.subTest(command):
                _, _, session = self.open(command=command)
                self.check(session.banner.get_revealed)
                self.assertEqual(session.banner.get_title(), message)

    def test_restart_stops_on_crash_loop(self):
        _, _, session = self.open(command="false", on_exit="restart")
        self.check(session.banner.get_revealed)
        self.assertIn("paused", session.banner.get_title())

    def test_broken_shell_lookup_still_starts_tool(self):
        from unittest import mock
        with mock.patch("clidesk.runner.login_environment", side_effect=RuntimeError), \
                mock.patch("threading.excepthook"):
            _, _, session = self.open(command="sleep 60")
            self.check(lambda: session.running)

    def test_confirm_before_closing(self):
        app, window, session = self.open(command="sleep 60", confirm_close=True)
        self.check(lambda: session.running)
        window.close()
        self.check(lambda: window.question)
        window.question.emit("response", "cancel")
        settle()
        self.assertTrue(session.running)
        window.close()
        self.check(lambda: window.question)
        window.question.emit("response", "close")
        self.check(lambda: not session.running and window not in app.get_windows())

    def test_force_quit_while_asking(self):
        app, window, session = self.open(command="sleep 60", confirm_close=True)
        self.check(lambda: session.running)
        window.close()
        self.check(lambda: window.question)
        app.close_all(True)
        self.check(lambda: not session.running and not app.get_windows())

    def test_title_bars(self):
        for setting, client_drawn in (("builtin", True), ("system", False)):
            for tabs in (False, True):
                with self.subTest(setting, tabs=tabs):
                    _, window, session = self.open(command="sleep 60", titlebar=setting, tabs=tabs)
                    self.check(lambda: session.running)
                    drawn = window.has_css_class("csd") or window.has_css_class("solid-csd")
                    # Weston leaves "system" frames to the application, like GNOME.
                    if client_drawn or os.environ["DISPLAY_KIND"] != "weston":
                        self.assertEqual(drawn, client_drawn)


if __name__ == "__main__":
    unittest.main()
