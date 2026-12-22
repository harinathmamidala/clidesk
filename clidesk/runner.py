"""The runtime of a generated application: terminal windows around one CLI tool."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .environment import child_environment, find_executable, login_environment  # noqa: E402
from .model import AppConfig, ConfigError, Store  # noqa: E402

try:
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte
except (ValueError, ImportError):
    Vte = None

VTE_MISSING = ("CLI Desk needs the VTE terminal library for GTK 4.\n"
               "On Arch-based systems run: sudo pacman -S vte4")

QUICK_EXIT = 1.0  # seconds; a run this short would only flash a window
CRASH_LOOP_SECONDS = 5.0
CRASH_LOOP_RUNS = 3
KILL_AFTER = 3.0

_URL = r"https?://[^\s<>\"'`{}|\\^\[\]]*[^\s<>\"'`{}|\\^\[\].,;:!?)]"
_PCRE2_MULTILINE = 0x400

_COLORS = {
    # dark: (foreground, background, 16 color palette)
    True: ("#ffffff", "#1d1d20", (
        "#241f31", "#c01c28", "#2ec27e", "#f5c211", "#1e78e4", "#9841bb", "#0ab9dc", "#c0bfbc",
        "#5e5c64", "#ed333b", "#57e389", "#f8e45c", "#51a1ff", "#c061cb", "#4fd2fd", "#f6f5f4")),
    False: ("#1e1e1e", "#ffffff", (
        "#241f31", "#c01c28", "#1f8a4c", "#a66f00", "#1e78e4", "#9841bb", "#087f99", "#77767b",
        "#5e5c64", "#e01b24", "#26a269", "#b57d00", "#3584e4", "#a347ba", "#0a93b0", "#9a9996")),
}


def _rgba(text: str) -> Gdk.RGBA:
    color = Gdk.RGBA()
    color.parse(text)
    return color


def describe_exit(status: int) -> str:
    """Describe a wait status, e.g. "crashed (SIGSEGV)"."""
    code = os.waitstatus_to_exitcode(status)
    if code >= 0:
        return "finished" if code == 0 else f"exited with status {code}"
    try:
        name = signal.Signals(-code).name
    except ValueError:
        name = f"signal {-code}"
    return f"crashed ({name})" if -code in (signal.SIGSEGV, signal.SIGABRT, signal.SIGBUS,
                                            signal.SIGILL, signal.SIGFPE) else f"was stopped ({name})"


def is_clean_exit(status: int) -> bool:
    # Leaving a tool with Ctrl+C is a normal way to end it.
    return os.waitstatus_to_exitcode(status) in (0, -signal.SIGINT, 128 + signal.SIGINT)


class Session(Gtk.Box):
    """One terminal and the CLI process inside it."""

    def __init__(self, app: "CliApplication", config: AppConfig, on_finished, on_title):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app = app
        self.config = config
        self.on_finished = on_finished
        self.on_title = on_title
        self.pid: int | None = None
        self.closing = False
        self.started_at = 0.0
        self.quick_runs = 0

        self.banner = Adw.Banner(button_label="Restart", use_markup=False)
        self.banner.connect("button-clicked", lambda *_: self.start())
        self.append(self.banner)

        self.terminal = Vte.Terminal(hexpand=True, vexpand=True)
        self.terminal.set_scrollback_lines(10_000)
        self.terminal.set_mouse_autohide(True)
        self.terminal.set_allow_hyperlink(True)
        self.terminal.set_audible_bell(False)
        self.terminal.match_set_cursor_name(
            self.terminal.match_add_regex(
                Vte.Regex.new_for_match(_URL, -1, _PCRE2_MULTILINE), 0), "pointer")
        if config.font:
            self.terminal.set_font(Pango.FontDescription.from_string(config.font))
        self.terminal.connect("child-exited", self._on_child_exited)
        self.terminal.connect("window-title-changed", lambda *_: self.on_title(self))
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY,
                                 propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self._on_click)
        self.terminal.add_controller(click)
        self.append(Gtk.ScrolledWindow(child=self.terminal,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))

    @property
    def running(self) -> bool:
        return self.pid is not None

    @property
    def title(self) -> str:
        return self.terminal.get_window_title() or ""

    def apply_colors(self, dark: bool) -> None:
        foreground, background, palette = _COLORS[dark]
        self.terminal.set_colors(_rgba(foreground), _rgba(background), [_rgba(c) for c in palette])

    def start(self) -> None:
        self.banner.set_revealed(False)
        self.app.with_environment(self._spawn)

    def _spawn(self, base_env: dict[str, str]) -> None:
        if self.closing or self.running:
            return
        env = child_environment(base_env, self.config.env)
        cwd = self.config.working_directory()
        if not os.path.isdir(cwd):
            return self._fail(f"Working directory not found: {cwd}")
        argv = self.config.argv()
        executable = find_executable(argv[0], env, cwd)
        if executable is None:
            return self._fail(f"Command not found: {argv[0]}")
        self.terminal.reset(True, True)
        self.terminal.spawn_async(
            Vte.PtyFlags.DEFAULT, cwd, [executable, *argv[1:]],
            [f"{k}={v}" for k, v in env.items()],
            GLib.SpawnFlags(Vte.SPAWN_NO_PARENT_ENVV), None, None, -1, None, self._on_spawned)
        self.terminal.grab_focus()

    def _on_spawned(self, _terminal, pid, error, *_args) -> None:
        if error is not None:
            return self._fail(f"Could not start {self.config.command}: {error.message}")
        self.pid = pid
        self.started_at = time.monotonic()
        if self.closing:  # the window went away while the process was starting
            self.terminate()

    def _fail(self, message: str) -> None:
        self.banner.set_title(message)
        self.banner.set_revealed(True)

    def _on_child_exited(self, _terminal, status: int) -> None:
        self.pid = None
        if self.closing:
            return
        lifetime = time.monotonic() - self.started_at
        message = f"{self.config.name} {describe_exit(status)}"
        if self.config.on_exit == "restart":
            self.quick_runs = self.quick_runs + 1 if lifetime < CRASH_LOOP_SECONDS else 0
            if self.quick_runs < CRASH_LOOP_RUNS:
                return self.start()
            self.quick_runs = 0
            return self._fail(f"{message} repeatedly; automatic restart paused")
        if self.config.on_exit == "close" and is_clean_exit(status) and lifetime >= QUICK_EXIT:
            return self.on_finished(self)
        self._fail(message)

    def terminate(self) -> None:
        """Hang up like a closing terminal does; kill what ignores that."""
        self.closing = True
        pid = self.pid
        if pid is None:
            return
        self.app.hold()  # outlive the last window until the process is gone
        deadline = time.monotonic() + KILL_AFTER
        killed = False

        def send(sig: int) -> None:
            try:
                os.killpg(pid, sig)  # VTE makes the child a session leader
            except (ProcessLookupError, PermissionError):
                pass

        def poll() -> bool:
            nonlocal killed
            overdue = time.monotonic() - deadline
            if self.pid is None or overdue > 2:
                self.app.release()
                return GLib.SOURCE_REMOVE
            if overdue > 0 and not killed:
                killed = True
                send(signal.SIGKILL)
            return GLib.SOURCE_CONTINUE

        send(signal.SIGHUP)
        send(signal.SIGCONT)  # a stopped process would never see the hangup
        GLib.timeout_add(50, poll)

    def _on_click(self, gesture, _presses, x, y) -> None:
        if not gesture.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            return
        uri = self.terminal.check_hyperlink_at(x, y) or self.terminal.check_match_at(x, y)[0]
        # OSC 8 links are chosen by the program's output, so allow web links only.
        if uri and uri.startswith(("http://", "https://")):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            Gtk.UriLauncher(uri=uri).launch(self.get_root(), None, None)


class CliWindow(Gtk.ApplicationWindow):
    # Not an Adw.ApplicationWindow: that one can never have a system title bar.
    def __init__(self, app: "CliApplication", config: AppConfig):
        super().__init__(application=app, title=config.name)
        self.app = app
        self.config = config
        self.force_close = False
        self.question: Adw.AlertDialog | None = None
        self.add_css_class("clidesk-app")

        state = app.store.load_state(config.id)
        width, height = state.get("width"), state.get("height")
        if not (isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0):
            width, height = 960, 620
        self.set_default_size(width, height)
        if state.get("maximized") is True:
            self.maximize()

        self.tab_view = Adw.TabView()
        # Everything else TabView binds (Alt+1, Ctrl+PageUp, ...) belongs to the tool.
        self.tab_view.set_shortcuts(
            Adw.TabViewShortcuts.CONTROL_TAB | Adw.TabViewShortcuts.CONTROL_SHIFT_TAB
            if config.tabs else Adw.TabViewShortcuts.NONE)
        self.tab_view.connect("close-page", self._on_close_page)
        self.tab_view.connect("notify::selected-page", self._on_page_selected)

        # Not a primary menu: that would take F10 away from tools like htop.
        menu = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Menu",
                              menu_model=self._menu(), focus_on_click=False)
        new_tab = Gtk.Button(icon_name="tab-new-symbolic", tooltip_text="New Tab",
                             action_name="win.new-tab", focus_on_click=False)
        self.window_title = Adw.WindowTitle(title=config.name)
        view = Adw.ToolbarView(content=self.tab_view)
        if config.uses_system_titlebar():
            # GTK asks the desktop for a frame when a window has no titlebar
            # widget, and draws a plain one itself where that is unsupported.
            bar = Gtk.Box(css_classes=["clidesk-bar"])
            if config.tabs:
                bar.append(new_tab)
                bar.append(Adw.TabBar(view=self.tab_view, autohide=False, hexpand=True))
            else:
                bar.append(Gtk.Box(hexpand=True))
            bar.append(menu)
            for button in (new_tab, menu):
                button.add_css_class("flat")
                button.set_valign(Gtk.Align.CENTER)
            view.add_top_bar(bar)
        else:
            header = Adw.HeaderBar(title_widget=self.window_title)
            header.pack_end(menu)
            if config.tabs:
                header.pack_start(new_tab)
                view.add_top_bar(Adw.TabBar(view=self.tab_view))
            self.set_titlebar(header)
        self.set_child(view)

        for name, callback in (
            ("new-tab", lambda *_: self.add_session()),
            ("close-tab", lambda *_: self._close_tab()),
            ("copy", lambda *_: self._copy()),
            ("paste", lambda *_: self._terminal(lambda t: t.paste_clipboard())),
            ("zoom-in", lambda *_: self._zoom(1.1)),
            ("zoom-out", lambda *_: self._zoom(1 / 1.1)),
            ("zoom-reset", lambda *_: self._zoom(None)),
            ("fullscreen", lambda *_: self.unfullscreen() if self.is_fullscreen()
                else self.fullscreen()),
        ):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", callback)
            self.add_action(action)
        self.lookup_action("new-tab").set_enabled(config.tabs)

        self.connect("close-request", self._on_close_request)
        self.style = Adw.StyleManager.get_default()
        self._style_handler = self.style.connect("notify::dark", lambda *_: self._apply_colors())
        self.add_session()

    def _menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        opening = Gio.Menu()
        if not self.config.single_window:
            opening.append("New Window", "app.new-window")
        if self.config.tabs:
            opening.append("New Tab", "win.new-tab")
        menu.append_section(None, opening)
        editing = Gio.Menu()
        editing.append("Copy", "win.copy")
        editing.append("Paste", "win.paste")
        menu.append_section(None, editing)
        viewing = Gio.Menu()
        viewing.append("Zoom In", "win.zoom-in")
        viewing.append("Zoom Out", "win.zoom-out")
        viewing.append("Reset Zoom", "win.zoom-reset")
        viewing.append("Fullscreen", "win.fullscreen")
        menu.append_section(None, viewing)
        leaving = Gio.Menu()
        leaving.append("Quit", "app.quit")
        menu.append_section(None, leaving)
        return menu

    # Sessions

    def sessions(self) -> list[Session]:
        pages = self.tab_view.get_pages()
        return [pages.get_item(i).get_child() for i in range(pages.get_n_items())]

    def add_session(self) -> None:
        session = Session(self.app, self.config, self._on_finished, self._on_title)
        session.apply_colors(self.style.get_dark())
        page = self.tab_view.append(session)
        page.set_title(self.config.name)
        self.tab_view.set_selected_page(page)
        session.start()
        session.terminal.grab_focus()

    def _apply_colors(self) -> None:
        for session in self.sessions():
            session.apply_colors(self.style.get_dark())

    def _on_finished(self, session: Session) -> None:
        self.tab_view.close_page(self.tab_view.get_page(session))

    def _close_tab(self) -> None:
        if self.tab_view.get_n_pages() > 1:
            self.tab_view.close_page(self.tab_view.get_selected_page())
        else:
            self.close()

    def _on_close_page(self, view, page) -> bool:
        session = page.get_child()

        def finish(confirmed: bool) -> None:
            if confirmed:
                session.terminate()
            view.close_page_finish(page, confirmed)
            if confirmed and view.get_n_pages() == 0:
                self.close()

        self._confirm([session], finish)
        return Gdk.EVENT_STOP

    def _on_page_selected(self, *_args) -> None:
        page = self.tab_view.get_selected_page()
        if page:
            page.get_child().terminal.grab_focus()
            self._on_title(page.get_child())

    def _on_title(self, session: Session) -> None:
        if session.closing:
            return
        title = session.title
        self.tab_view.get_page(session).set_title(title or self.config.name)
        selected = self.tab_view.get_selected_page()
        if selected and selected.get_child() is session:
            name = self.config.name
            distinct = title and title.casefold() != name.casefold()
            self.window_title.set_subtitle(title if distinct else "")
            self.set_title(f"{title} — {name}" if distinct else name)

    # Closing

    def _confirm(self, sessions: list[Session], callback) -> None:
        if (self.force_close or not self.config.confirm_close
                or not any(s.running for s in sessions)):
            return callback(True)
        dialog = Adw.AlertDialog(heading=f"Close {self.config.name}?",
                                 body="It is still running and unsaved work may be lost.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("close", "Close")
        dialog.set_response_appearance("close", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def respond(_dialog, response: str) -> None:
            self.question = None
            callback(response == "close")

        dialog.connect("response", respond)
        self.question = dialog
        dialog.present(self)

    def _on_close_request(self, *_args) -> bool:
        if not self.force_close and self.question:
            return Gdk.EVENT_STOP  # already asking

        def finish(confirmed: bool) -> None:
            if not confirmed:
                return
            if self.question:
                self.question.force_close()
            self._save_state()
            self.style.disconnect(self._style_handler)
            for session in self.sessions():
                session.terminate()
            self.destroy()  # close() is ignored while a close request is handled

        self._confirm(self.sessions(), finish)
        return Gdk.EVENT_STOP

    def _save_state(self) -> None:
        width, height = self.get_default_size()
        try:
            self.app.store.save_state(self.config.id, {
                "width": width, "height": height, "maximized": self.is_maximized()})
        except (OSError, ConfigError) as error:
            print(f"clidesk: cannot save window state: {error}", file=sys.stderr)

    # Actions on the current terminal

    def _terminal(self, callback) -> None:
        page = self.tab_view.get_selected_page()
        if page:
            callback(page.get_child().terminal)

    def _copy(self) -> None:
        self._terminal(lambda t: t.get_has_selection()
                       and t.copy_clipboard_format(Vte.Format.TEXT))

    def _zoom(self, factor: float | None) -> None:
        self._terminal(lambda t: t.set_font_scale(
            1.0 if factor is None else min(4.0, max(0.4, t.get_font_scale() * factor))))


class CliApplication(Adw.Application):
    """One process per generated app, separate from every other generated app."""

    def __init__(self, store: Store, config: AppConfig):
        super().__init__(application_id=config.app_id)
        self.store = store
        self.config = config
        self._env: dict[str, str] | None = None
        self._env_waiters: list | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        for name, callback in (
            ("new-window", lambda *_: self.open_window()),
            ("quit", lambda *_: self.close_all(False)),
            ("force-quit", lambda *_: self.close_all(True)),
        ):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", callback)
            self.add_action(action)
        # Shift is always part of a letter shortcut: plain Ctrl belongs to the tool.
        for action, accels in {
            "app.new-window": ["<Control><Shift>n"],
            "app.quit": ["<Control><Shift>q"],
            "win.new-tab": ["<Control><Shift>t"],
            "win.close-tab": ["<Control><Shift>w"],
            "win.copy": ["<Control><Shift>c"],
            "win.paste": ["<Control><Shift>v"],
            "win.zoom-in": ["<Control>plus", "<Control>equal", "<Control>KP_Add"],
            "win.zoom-out": ["<Control>minus", "<Control>KP_Subtract"],
            "win.zoom-reset": ["<Control>0", "<Control>KP_0"],
        }.items():
            self.set_accels_for_action(action, accels)
        css = Gtk.CssProvider()
        css.load_from_string("window.clidesk-app { background: @view_bg_color; }"
                             "window.clidesk-app headerbar { background: none; box-shadow: none; }"
                             ".clidesk-bar { padding: 0 4px; }"
                             ".clidesk-bar button { min-height: 24px; min-width: 24px; padding: 2px; }"
                             "window.clidesk-app vte-terminal { padding: 6px; }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self) -> None:
        self.open_window()

    def open_window(self) -> None:
        try:  # pick up edits made since the last window opened
            self.config = self.store.load(self.config.id)
        except ConfigError as error:
            print(f"clidesk: {error}", file=sys.stderr)
        windows = [w for w in self.get_windows() if isinstance(w, CliWindow)]
        existing = windows[0] if windows else None  # most recently focused first
        if self.config.single_window and existing:
            return existing.present()
        Adw.StyleManager.get_default().set_color_scheme({
            "dark": Adw.ColorScheme.FORCE_DARK,
            "light": Adw.ColorScheme.FORCE_LIGHT,
        }.get(self.config.theme, Adw.ColorScheme.DEFAULT))
        CliWindow(self, self.config).present()

    def close_all(self, force: bool) -> None:
        for window in list(self.get_windows()):
            if isinstance(window, CliWindow):
                window.force_close = window.force_close or force
                window.close()

    def with_environment(self, callback) -> None:
        """Call back with the login environment, probing it once off-thread."""
        if self._env is not None:
            return callback(self._env)
        if self._env_waiters is not None:
            return self._env_waiters.append(callback)
        self._env_waiters = [callback]

        def done(env: dict[str, str]) -> bool:
            self._env = env
            waiters, self._env_waiters = self._env_waiters, None
            for waiter in waiters:
                waiter(env)
            return GLib.SOURCE_REMOVE

        def probe() -> None:
            env = dict(os.environ)
            try:
                env = login_environment()
            finally:  # whatever happens, the terminals are waiting for this
                GLib.idle_add(done, env)

        threading.Thread(target=probe, daemon=True).start()


def _set_process_identity(config: AppConfig) -> None:
    GLib.set_prgname(config.app_id)  # WM_CLASS on X11
    GLib.set_application_name(config.name)
    try:
        with open("/proc/self/comm", "w", encoding="utf-8") as comm:
            comm.write(config.name)
    except OSError:
        pass


def show_error(title: str, message: str) -> int:
    """Launched from a menu there is no stderr to read, so open a window."""
    print(f"clidesk: {title}: {message}", file=sys.stderr)
    app = Adw.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(app) -> None:
        view = Adw.ToolbarView(content=Adw.StatusPage(
            icon_name="dialog-error-symbolic", title=GLib.markup_escape_text(title),
            description=GLib.markup_escape_text(message)))
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        Adw.ApplicationWindow(application=app, title=title, content=view,
                              default_width=520, default_height=360).present()

    app.connect("activate", activate)
    app.run([])
    return 1


def run(store: Store, app_id: str, new_window: bool = False) -> int:
    try:
        config = store.load(app_id)
    except ConfigError as error:
        return show_error("Cannot open application", str(error))
    if Vte is None:
        return show_error("Terminal library missing", VTE_MISSING)
    _set_process_identity(config)
    app = CliApplication(store, config)
    if new_window:
        app.register(None)
        if app.get_is_remote():
            app.activate_action("new-window", None)
            app.get_dbus_connection().flush_sync(None)
            return 0
    return app.run([])
