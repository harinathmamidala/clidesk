"""The dashboard: create, launch, edit and delete generated applications."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import BUILDER_ID, __version__, control, desktop  # noqa: E402
from .environment import find_executable, login_environment  # noqa: E402
from .icons import IMAGE_SUFFIXES, current_icon, generated_svg, installed_icon  # noqa: E402
from .model import ON_EXIT, THEMES, TITLEBARS, AppConfig, ConfigError, Store  # noqa: E402
from .runner import VTE_MISSING, Vte  # noqa: E402

_ON_EXIT_LABELS = {"close": "Close the window", "hold": "Keep the window open",
                   "restart": "Restart the command"}
_THEME_LABELS = {"system": "Follow system", "dark": "Dark", "light": "Light"}
_TITLEBAR_LABELS = {"auto": "Automatic", "system": "System", "builtin": "Built-in"}


def _texture(source: Path | bytes) -> Gdk.Texture | None:
    try:
        if isinstance(source, bytes):
            return Gdk.Texture.new_from_bytes(GLib.Bytes.new(source))
        return Gdk.Texture.new_from_filename(str(source))
    except GLib.Error:
        return None


def _set_icon(image: Gtk.Image, source: Path | bytes | None) -> None:
    texture = _texture(source) if source else None
    if texture:
        image.set_from_paintable(texture)
    else:
        image.set_from_icon_name("application-x-executable")


class EnvRow(Adw.ActionRow):
    """One editable NAME=VALUE pair."""

    def __init__(self, key: str, value: str, on_remove):
        super().__init__()
        self.key = Gtk.Entry(text=key, placeholder_text="NAME", valign=Gtk.Align.CENTER,
                             width_chars=14)
        self.value = Gtk.Entry(text=value, placeholder_text="Value", valign=Gtk.Align.CENTER,
                               hexpand=True)
        remove = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Remove",
                            valign=Gtk.Align.CENTER, css_classes=["flat"])
        remove.connect("clicked", lambda *_: on_remove(self))
        box = Gtk.Box(spacing=8, hexpand=True, margin_top=8, margin_bottom=8,
                      margin_start=12, margin_end=12)
        for child in (self.key, self.value, remove):
            box.append(child)
        self.set_child(box)
        self.set_activatable(False)


class EditDialog(Adw.Dialog):
    def __init__(self, window: "BuilderWindow", config: AppConfig):
        self.creating = not config.id
        super().__init__(title="New Application" if self.creating else f"Edit {config.name}",
                         content_width=580, content_height=720)
        self.window = window
        self.config = config
        self.icon = config.icon
        self.env_rows: list[EnvRow] = []

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        self.save_button = Gtk.Button(label="Create Application" if self.creating else "Save",
                                      css_classes=["suggested-action"])
        self.save_button.connect("clicked", lambda *_: self._save())
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        header.pack_start(cancel)
        header.pack_end(self.save_button)

        page = Adw.PreferencesPage()
        page.add(self._icon_group())
        page.add(self._command_group())
        page.add(self._env_group())
        page.add(self._behavior_group())

        self.toasts = Adw.ToastOverlay(child=page)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(header)
        self.set_child(view)
        self.set_default_widget(self.save_button)
        self.set_focus(self.command)
        self._changed()

    def _icon_group(self) -> Adw.PreferencesGroup:
        self.preview = Gtk.Image(pixel_size=96)
        choose = Gtk.Button(label="Choose Icon…", css_classes=["pill"])
        choose.connect("clicked", lambda *_: self._choose_icon())
        self.reset_icon = Gtk.Button(label="Use Default", css_classes=["pill"])
        self.reset_icon.connect("clicked", lambda *_: self._set_icon_path(""))
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        buttons.append(choose)
        buttons.append(self.reset_icon)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(self.preview)
        box.append(buttons)
        group = Adw.PreferencesGroup()
        group.add(box)
        return group

    def _entry(self, group, title: str, text: str) -> Adw.EntryRow:
        row = Adw.EntryRow(title=title, text=text, activates_default=True)
        group.add(row)
        return row

    def _command_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        self.command = self._entry(group, "Command (e.g. claude, nvim, htop)", self.config.command)
        self.warning = Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"])
        self.command.add_suffix(self.warning)
        self.name = self._entry(group, "Application name", self.config.name)
        self.description = self._entry(group, "Description (optional)", self.config.description)
        self.args = self._entry(group, "Arguments (optional)", self.config.args)
        self.cwd = self._entry(group, "Working directory (default: home)", self.config.cwd)
        browse = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Choose Folder",
                            valign=Gtk.Align.CENTER, css_classes=["flat"])
        browse.connect("clicked", lambda *_: self._choose_folder())
        self.cwd.add_suffix(browse)
        for row in (self.command, self.name):
            row.connect("changed", lambda *_: self._changed())
        return group

    def _env_group(self) -> Adw.PreferencesGroup:
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add Variable",
                         css_classes=["flat"])
        add.connect("clicked", lambda *_: self._add_env("", "").key.grab_focus())
        self.env_group = Adw.PreferencesGroup(
            title="Environment Variables", header_suffix=add,
            description="Added to the environment of your login shell")
        for key, value in self.config.env.items():
            self._add_env(key, value)
        return self.env_group

    def _behavior_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Behavior")

        def switch(title: str, subtitle: str, active: bool) -> Adw.SwitchRow:
            row = Adw.SwitchRow(title=title, subtitle=subtitle, active=active)
            group.add(row)
            return row

        def combo(title: str, subtitle: str, labels: list[str], selected: int) -> Adw.ComboRow:
            row = Adw.ComboRow(title=title, subtitle=subtitle,
                               model=Gtk.StringList.new(labels), selected=selected)
            group.add(row)
            return row

        c = self.config
        self.tabs = switch("Tabs", "Allow several sessions in one window", c.tabs)
        self.single = switch("Single window", "Launching again focuses the open window",
                             c.single_window)
        self.confirm = switch("Confirm before closing", "Ask while the command is still running",
                              c.confirm_close)
        self.on_exit = combo("When the command ends",
                             "Errors always stay visible unless restarting",
                             [_ON_EXIT_LABELS[k] for k in ON_EXIT], ON_EXIT.index(c.on_exit)
                             if c.on_exit in ON_EXIT else 0)
        self.theme = combo("Colors", "", [_THEME_LABELS[k] for k in THEMES],
                           THEMES.index(c.theme) if c.theme in THEMES else 0)
        self.titlebar = combo("Title bar", "Automatic uses the system one on KDE Plasma",
                              [_TITLEBAR_LABELS[k] for k in TITLEBARS],
                              TITLEBARS.index(c.titlebar) if c.titlebar in TITLEBARS else 0)
        self.font = self._entry(group, "Font (e.g. JetBrains Mono 11)", c.font)
        return group

    def _add_env(self, key: str, value: str) -> EnvRow:
        def remove(row: EnvRow) -> None:
            self.env_rows.remove(row)
            self.env_group.remove(row)

        row = EnvRow(key, value, remove)
        self.env_rows.append(row)
        self.env_group.add(row)
        return row

    def _changed(self) -> None:
        command, name = self.command.get_text(), self.name.get_text()
        self.save_button.set_sensitive(bool(command.strip() and name.strip()))
        try:
            argv = AppConfig(name=name, command=command).argv()
        except ValueError:
            argv = []
        env = self.window.login_env
        missing = bool(argv and env is not None
                       and find_executable(argv[0], env, str(Path.home())) is None)
        self.warning.set_visible(missing)
        self.warning.set_tooltip_text(f"“{argv[0]}” was not found in your PATH" if missing else "")
        self._update_preview()

    def _update_preview(self) -> None:
        source: Path | bytes | None
        if self.icon:
            source = Path(self.icon)
        else:
            source = (installed_icon(self.command.get_text())
                      or generated_svg(self.name.get_text()).encode())
        _set_icon(self.preview, source)
        self.reset_icon.set_visible(bool(self.icon))

    def _set_icon_path(self, path: str) -> None:
        self.icon = path
        self._update_preview()

    def _choose_icon(self) -> None:
        images = Gtk.FileFilter(name="Images")
        for suffix in IMAGE_SUFFIXES:
            images.add_suffix(suffix[1:])

        def done(dialog, result) -> None:
            try:
                self._set_icon_path(dialog.open_finish(result).get_path() or "")
            except GLib.Error:
                pass  # cancelled

        Gtk.FileDialog(title="Choose Icon", default_filter=images).open(self.window, None, done)

    def _choose_folder(self) -> None:
        def done(dialog, result) -> None:
            try:
                self.cwd.set_text(dialog.select_folder_finish(result).get_path() or "")
            except GLib.Error:
                pass  # cancelled

        Gtk.FileDialog(title="Choose Working Directory").select_folder(self.window, None, done)

    def _collect(self) -> AppConfig:
        env = {}
        for row in self.env_rows:
            key, value = row.key.get_text().strip(), row.value.get_text()
            if not key and not value:
                continue
            if key in env:
                raise ConfigError(f"{key} is set twice.")
            env[key] = value
        return replace(
            self.config,
            name=self.name.get_text().strip(), command=self.command.get_text().strip(),
            args=self.args.get_text().strip(), description=self.description.get_text().strip(),
            cwd=self.cwd.get_text().strip(), env=env, icon=self.icon,
            tabs=self.tabs.get_active(), single_window=self.single.get_active(),
            confirm_close=self.confirm.get_active(), on_exit=ON_EXIT[self.on_exit.get_selected()],
            theme=THEMES[self.theme.get_selected()],
            titlebar=TITLEBARS[self.titlebar.get_selected()], font=self.font.get_text().strip())

    def _save(self) -> None:
        try:
            config = self._collect()
            desktop.install(self.window.store, config)
        except (ConfigError, OSError) as error:
            self.toasts.add_toast(Adw.Toast(title=str(error), use_markup=False))
            return
        self.close()
        self.window.on_saved(config, self.creating)


class AppRow(Adw.ActionRow):
    def __init__(self, window: "BuilderWindow", config: AppConfig):
        super().__init__(title=config.name, use_markup=False,
                         subtitle=config.description or f"{config.command} {config.args}".strip(),
                         subtitle_lines=1, title_lines=1)
        self.window = window
        self.config = config

        image = Gtk.Image(pixel_size=48, margin_top=8, margin_bottom=8)
        _set_icon(image, current_icon(window.store, config.id))
        self.add_prefix(image)

        self.status = Gtk.Label(label="Running", css_classes=["success", "caption"])
        self.add_suffix(self.status)
        self.stop = Gtk.Button(icon_name="media-playback-stop-symbolic", tooltip_text="Close",
                               valign=Gtk.Align.CENTER, css_classes=["flat"])
        self.stop.connect("clicked", lambda *_: control.activate_action(config.app_id, "quit"))
        self.add_suffix(self.stop)
        launch = Gtk.Button(label="Launch", valign=Gtk.Align.CENTER)
        launch.connect("clicked", lambda *_: window.launch(config))
        self.add_suffix(launch)

        group = Gio.SimpleActionGroup()
        for name, callback in (("edit", window.edit), ("duplicate", window.duplicate),
                               ("delete", window.delete)):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", lambda _a, _p, cb=callback: cb(config))
            group.add_action(action)
        self.insert_action_group("row", group)
        menu = Gio.Menu()
        menu.append("Edit…", "row.edit")
        menu.append("Duplicate…", "row.duplicate")
        menu.append("Delete…", "row.delete")
        self.add_suffix(Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu,
                                       tooltip_text="More", valign=Gtk.Align.CENTER,
                                       css_classes=["flat"]))
        self._set_running(False)
        self.watch = Gio.bus_watch_name(Gio.BusType.SESSION, config.app_id,
                                        Gio.BusNameWatcherFlags.NONE,
                                        lambda *_: self._set_running(True),
                                        lambda *_: self._set_running(False))

    def _set_running(self, running: bool) -> None:
        self.status.set_visible(running)
        self.stop.set_visible(running)

    def unwatch(self) -> None:
        Gio.bus_unwatch_name(self.watch)


class BuilderWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, store: Store):
        super().__init__(application=app, title="CLI Desk", default_width=760, default_height=600)
        self.store = store
        self.login_env: dict[str, str] | None = None
        self.rows: list[AppRow] = []

        create = Gtk.Button(child=Adw.ButtonContent(icon_name="list-add-symbolic",
                                                    label="Create New Application"),
                            css_classes=["suggested-action"], action_name="win.create")
        header = Adw.HeaderBar()
        header.pack_start(create)
        menu = Gio.Menu()
        menu.append("About CLI Desk", "win.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       primary=True, tooltip_text="Menu"))

        for name, callback in (("create", lambda *_: self.create()),
                               ("about", lambda *_: self._about())):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", callback)
            self.add_action(action)
        app.set_accels_for_action("win.create", ["<Control>n"])

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE,
                                css_classes=["boxed-list"], valign=Gtk.Align.START)
        clamp = Adw.Clamp(child=self.list, maximum_size=720, margin_top=24, margin_bottom=24,
                          margin_start=12, margin_end=12)
        empty = Adw.StatusPage(
            icon_name="utilities-terminal-symbolic", title="No Applications Yet",
            description="Turn a command-line tool into its own desktop application",
            child=Gtk.Button(label="Create New Application", halign=Gtk.Align.CENTER,
                             css_classes=["pill", "suggested-action"], action_name="win.create"))
        self.stack = Gtk.Stack()
        self.stack.add_named(empty, "empty")
        self.stack.add_named(Gtk.ScrolledWindow(child=clamp,
                                                hscrollbar_policy=Gtk.PolicyType.NEVER), "list")

        self.toasts = Adw.ToastOverlay(child=self.stack)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(header)
        view.add_top_bar(Adw.Banner(title=VTE_MISSING, use_markup=False, revealed=Vte is None))
        self.set_content(view)
        self.refresh()

    def refresh(self) -> None:
        for row in self.rows:
            row.unwatch()
            self.list.remove(row)
        self.rows = [AppRow(self, config) for config in self.store.list()]
        for row in self.rows:
            self.list.append(row)
        self.stack.set_visible_child_name("list" if self.rows else "empty")

    def toast(self, title: str, **properties) -> Adw.Toast:
        toast = Adw.Toast(title=title, use_markup=False, **properties)
        self.toasts.add_toast(toast)
        return toast

    def launch(self, config: AppConfig) -> None:
        # Going through the entry gives the app its startup notification and
        # leaves it independent of the dashboard, as when started from a menu.
        entry = desktop.entry_path(config)
        try:
            if not entry.is_file():
                desktop.sync(self.store)
            info = Gio.DesktopAppInfo.new_from_filename(str(entry))
            if info is None:
                raise ConfigError(f"The launcher entry of {config.name} is broken.")
            info.launch(None, self.get_display().get_app_launch_context())
        except (GLib.Error, ConfigError, OSError, TypeError) as error:
            self.toast(f"Could not launch {config.name}: {getattr(error, 'message', error)}")

    def create(self) -> None:
        EditDialog(self, AppConfig(name="", command="")).present(self)

    def edit(self, config: AppConfig) -> None:
        EditDialog(self, config).present(self)

    def duplicate(self, config: AppConfig) -> None:
        copy = replace(config, id="", name=f"{config.name} (copy)", env=dict(config.env))
        EditDialog(self, copy).present(self)

    def delete(self, config: AppConfig) -> None:
        dialog = Adw.AlertDialog(
            heading=f"Delete {config.name}?",
            body=f"The application and its settings are removed, and open windows are closed. "
                 f"The {config.command} command itself stays installed.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def respond(_dialog, response: str) -> None:
            if response != "delete":
                return
            control.activate_action(config.app_id, "force-quit")
            try:
                desktop.uninstall(self.store, config)
            except OSError as error:
                self.toast(f"Could not delete {config.name}: {error}")
            self.refresh()

        dialog.connect("response", respond)
        dialog.present(self)

    def on_saved(self, config: AppConfig, created: bool) -> None:
        self.refresh()
        if created:
            toast = self.toast(f"{config.name} is now in your application launcher",
                               button_label="Launch")
            toast.connect("button-clicked", lambda *_: self.launch(config))
        elif control.is_running(config.app_id):
            self.toast("Changes apply to newly opened windows")

    def _about(self) -> None:
        Adw.AboutDialog(application_name="CLI Desk", application_icon=BUILDER_ID,
                        version=__version__,
                        comments="Turns command-line tools into standalone desktop apps.",
                        ).present(self)


class BuilderApplication(Adw.Application):
    def __init__(self, store: Store):
        super().__init__(application_id=BUILDER_ID)
        self.store = store

    def do_activate(self) -> None:
        window = self.get_active_window()
        if window is None:
            desktop.sync(self.store)
            window = BuilderWindow(self, self.store)
            threading.Thread(target=self._load_env, args=(window,), daemon=True).start()
        window.present()

    @staticmethod
    def _load_env(window: BuilderWindow) -> None:
        env = login_environment()
        GLib.idle_add(lambda: setattr(window, "login_env", env))


def run(store: Store) -> int:
    GLib.set_prgname(BUILDER_ID)
    GLib.set_application_name("CLI Desk")
    return BuilderApplication(store).run([])
