"""Command line entry point."""

from __future__ import annotations

import argparse
import importlib
import sys

from . import __version__, desktop
from .model import ON_EXIT, THEMES, TITLEBARS, AppConfig, ConfigError, Store


def _env_pair(text: str) -> tuple[str, str]:
    key, sep, value = text.partition("=")
    if not sep:
        raise argparse.ArgumentTypeError("expected NAME=VALUE")
    return key, value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clidesk", description="Turn command-line tools into standalone desktop apps. "
                                    "Without a command, opens the dashboard.")
    parser.add_argument("--version", action="version", version=f"clidesk {__version__}")
    commands = parser.add_subparsers(dest="action", metavar="command")

    create = commands.add_parser("create", help="create an application")
    create.add_argument("name")
    create.add_argument("command", help="command to launch, e.g. nvim")
    create.add_argument("--args", default="", help="arguments, as one quoted string")
    create.add_argument("--description", default="")
    create.add_argument("--icon", default="", help="path of an image")
    create.add_argument("--cwd", default="", help="working directory (default: home)")
    create.add_argument("--env", action="append", type=_env_pair, default=[], metavar="NAME=VALUE")
    create.add_argument("--tabs", action="store_true", help="enable tabs")
    create.add_argument("--single-window", action="store_true",
                        help="focus the open window instead of opening another")
    create.add_argument("--confirm-close", action="store_true")
    create.add_argument("--on-exit", choices=ON_EXIT, default="close")
    create.add_argument("--theme", choices=THEMES, default="system")
    create.add_argument("--titlebar", choices=TITLEBARS, default="auto",
                        help="auto uses the desktop's own title bar on KDE Plasma")
    create.add_argument("--font", default="", help='e.g. "JetBrains Mono 11"')

    run = commands.add_parser("run", help="open an application")
    run.add_argument("id")
    run.add_argument("--new-window", action="store_true")
    commands.add_parser("list", help="list applications")
    for name, text in (("stop", "close an application"), ("delete", "delete an application")):
        commands.add_parser(name, help=text).add_argument("id")
    commands.add_parser("sync", help="repair launcher entries, e.g. after moving CLI Desk")
    return parser


def main(argv: list[str] | None = None) -> int:
    options = build_parser().parse_args(argv)
    store = Store()
    try:
        return _dispatch(options, store)
    except (ConfigError, OSError) as error:
        print(f"clidesk: {error}", file=sys.stderr)
        return 1


def _gui(module: str):
    """Import a GUI module, turning a missing library into a usable message."""
    try:
        return importlib.import_module(f".{module}", __package__)
    except (ImportError, ValueError) as error:  # gi raises ValueError for versions
        raise ConfigError(f"A required library is missing: {error}\n"
                          "Install GTK 4, libadwaita, VTE for GTK 4 and their Python "
                          "(PyGObject) bindings; see the README.") from None


def _dispatch(options: argparse.Namespace, store: Store) -> int:
    action = options.action
    if action is None:
        return _gui("builder").run(store)
    if action == "run":
        return _gui("runner").run(store, options.id, options.new_window)
    if action == "create":
        values = {k: v for k, v in vars(options).items() if k != "action"}
        values["env"] = dict(values["env"])
        config = AppConfig(**values)
        desktop.install(store, config)
        print(config.id)
        return 0
    if action == "sync":
        print(f"Updated {desktop.sync(store)} launcher entries.")
        return 0

    control = _gui("control")
    if action == "list":
        for config in store.list():
            state = "running" if control.is_running(config.app_id) else "-"
            print(f"{config.id}\t{state}\t{config.name}\t{config.command} {config.args}".rstrip())
        return 0
    config = store.load(options.id)
    if action == "delete":
        control.activate_action(config.app_id, "force-quit")
        desktop.uninstall(store, config)
    elif not control.activate_action(config.app_id, "quit"):
        raise ConfigError(f"{config.name} is not running.")
    return 0
