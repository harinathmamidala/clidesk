"""Registers generated applications with the desktop (freedesktop.org entries).

This is the only module that knows how the host OS lists applications. Support
for another platform means providing install/uninstall/is_installed for it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .icons import current_icon, install_icon, render_icon
from .model import AppConfig, ConfigError, Store, data_home, write_atomic


def applications_dir() -> Path:
    return data_home() / "applications"


def launcher_command() -> list[str]:
    """The command that generated entries use to call back into CLI Desk."""
    launcher = os.environ.get("CLIDESK_LAUNCHER")
    if launcher:
        return [launcher]
    script = Path(__file__).resolve().parent.parent / "bin" / "clidesk"
    if script.is_file():
        return [str(script)]
    return [sys.executable, "-m", "clidesk"]


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\")


def _exec_arg(arg: str) -> str:
    """Quote one Exec argument, following the Desktop Entry Specification."""
    arg = arg.replace("%", "%%")
    if arg and all(c.isalnum() or c in "/._-+=:,@%" for c in arg):
        return arg
    for char in ("\\", '"', "`", "$"):
        arg = arg.replace(char, "\\" + char)
    return f'"{arg}"'


def _exec(argv: list[str]) -> str:
    return _escape(" ".join(_exec_arg(a) for a in argv))


def entry_path(config: AppConfig) -> Path:
    return applications_dir() / f"{config.app_id}.desktop"


def desktop_entry(config: AppConfig, icon: Path, launcher: list[str] | None = None) -> str:
    launcher = launcher or launcher_command()
    run = launcher + ["run", config.id]
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.5",
        f"Name={_escape(config.name)}",
        f"Comment={_escape(config.description or f'Runs {config.command}')}",
        f"Exec={_exec(run)}",
        # Menus hide the entry while CLI Desk itself is not installed.
        f"TryExec={_escape(launcher[0])}",
        f"Icon={_escape(str(icon))}",
        "Terminal=false",
        "Categories=Utility;",
        "StartupNotify=true",
        f"StartupWMClass={config.app_id}",
        f"X-CliDesk-Id={config.id}",
    ]
    if config.single_window:
        lines.append("SingleMainWindow=true")
    else:
        lines += [
            "Actions=new-window;",
            "",
            "[Desktop Action new-window]",
            "Name=New Window",
            f"Exec={_exec(run + ['--new-window'])}",
        ]
    return "\n".join(lines) + "\n"


def _refresh_database() -> None:
    tool = shutil.which("update-desktop-database")
    if tool:
        subprocess.run([tool, "-q", str(applications_dir())], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _working_launcher(entry: Path) -> list[str] | None:
    """The launcher an existing entry uses, if that is still installed."""
    try:
        lines = entry.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        if line.startswith("TryExec="):
            launcher = line.removeprefix("TryExec=").replace("\\\\", "\\")
            if os.path.basename(launcher).lower().startswith("clidesk") and os.access(launcher, os.X_OK):
                return [launcher]
    return None


def _write_entry(config: AppConfig, icon: Path, launcher: list[str] | None = None) -> bool:
    path = entry_path(config)
    text = desktop_entry(config, icon, launcher)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, text, 0o644)
    return True


def install(store: Store, config: AppConfig) -> None:
    """Create or update an application: config, icon and launcher entry."""
    config.validate()
    rendered = render_icon(config)  # fail on a bad image before writing anything
    store.save(config)
    icon = install_icon(store, config, rendered)
    store.save(config)
    _write_entry(config, icon)
    _refresh_database()


def uninstall(store: Store, config: AppConfig) -> None:
    entry_path(config).unlink(missing_ok=True)
    store.delete(config.id)
    _refresh_database()


def _remove_orphans(store: Store, configs: list[AppConfig]) -> int:
    """Drop entries we generated under another id or for a deleted application."""
    expected = {entry_path(config) for config in configs}
    removed = 0
    for path in applications_dir().glob("*.desktop"):
        if path in expected:
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        ids = [line.partition("=")[2] for line in lines if line.startswith("X-CliDesk-Id=")]
        if not ids or not path.name.endswith(f".{ids[0]}.desktop"):
            continue
        try:  # an unreadable config is not a deleted one
            if ids[0] not in {c.id for c in configs} and store.dir(ids[0]).exists():
                continue
        except ConfigError:
            continue
        path.unlink(missing_ok=True)
        removed += 1
    return removed


def sync(store: Store) -> int:
    """Rewrite entries that are missing or stale, e.g. after CLI Desk moved.

    Entries whose launcher still works keep it, so opening a source checkout
    does not take over the applications of an installed copy.
    """
    configs = store.list()
    changed = _remove_orphans(store, configs)
    for config in configs:
        icon = current_icon(store, config.id)
        try:
            if icon is None:
                config.icon = ""
                install(store, config)
                changed += 1
            else:
                changed += _write_entry(config, icon, _working_launcher(entry_path(config)))
        except (ConfigError, OSError) as error:
            print(f"clidesk: {config.name}: {error}", file=sys.stderr)
    if changed:
        _refresh_database()
    return changed
