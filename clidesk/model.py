"""Application configurations and their on-disk store. No GUI imports here."""

from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import shutil
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_ID_PREFIX

ON_EXIT = ("close", "hold", "restart")
THEMES = ("system", "dark", "light")
TITLEBARS = ("auto", "system", "builtin")

_ID_RE = re.compile(r"[a-z][a-z0-9_]*")
_ENV_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ConfigError(ValueError):
    """A configuration the user needs to fix; the message is shown as is."""


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def _has_control_chars(text: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in text)


@dataclass
class AppConfig:
    name: str
    command: str
    id: str = ""
    args: str = ""
    description: str = ""
    cwd: str = ""
    env: dict[str, str] = field(default_factory=dict)
    # "" picks an icon automatically, otherwise the path of an image that the
    # store copies next to the configuration.
    icon: str = ""
    tabs: bool = False
    single_window: bool = False
    confirm_close: bool = False
    on_exit: str = "close"
    theme: str = "system"
    font: str = ""
    titlebar: str = "auto"

    @property
    def app_id(self) -> str:
        """Identity used for D-Bus, the Wayland app_id and the .desktop file."""
        return APP_ID_PREFIX + self.id

    def argv(self) -> list[str]:
        return shlex.split(self.command) + shlex.split(self.args)

    def working_directory(self) -> str:
        return os.path.expanduser(self.cwd) if self.cwd else str(Path.home())

    def uses_system_titlebar(self) -> bool:
        """Automatic means the desktop's own title bar on KDE Plasma only."""
        if self.titlebar == "auto":
            return "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
        return self.titlebar == "system"

    def validate(self) -> None:
        if not self.name.strip():
            raise ConfigError("Enter an application name.")
        if _has_control_chars(self.name) or _has_control_chars(self.description):
            raise ConfigError("The name and description must be a single line.")
        for label, value in (("command", self.command), ("arguments", self.args)):
            if "\0" in value:
                raise ConfigError(f"The {label} contain an invalid character.")
            try:
                parts = shlex.split(value)
            except ValueError as error:
                raise ConfigError(f"Check the quotes in the {label}: {error}.") from None
            if label == "command" and (not parts or not parts[0]):
                raise ConfigError("Enter the command to run.")
        if self.cwd and not os.path.isabs(os.path.expanduser(self.cwd)):
            raise ConfigError("The working directory must be an absolute path or start with ~.")
        if self.cwd and not os.path.isdir(self.working_directory()):
            raise ConfigError(f"The working directory does not exist: {self.cwd}")
        for key, value in self.env.items():
            if not _ENV_RE.fullmatch(key):
                raise ConfigError(f"Invalid environment variable name: {key!r}")
            if "\0" in value:
                raise ConfigError(f"The value of {key} contains an invalid character.")
        if self.on_exit not in ON_EXIT:
            raise ConfigError(f"on_exit must be one of: {', '.join(ON_EXIT)}")
        if self.theme not in THEMES:
            raise ConfigError(f"theme must be one of: {', '.join(THEMES)}")
        if self.titlebar not in TITLEBARS:
            raise ConfigError(f"titlebar must be one of: {', '.join(TITLEBARS)}")


def new_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:32].strip("_")
    if not slug or not slug[0].isalpha():
        slug = f"app_{slug}".rstrip("_")
    return f"{slug}_{secrets.token_hex(3)}"


def write_atomic(path: Path, text: str, mode: int = 0o600) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class Store:
    """One directory per application, holding its config, icon and window state."""

    def __init__(self, root: Path | None = None):
        self.root = root or data_home() / "clidesk" / "apps"

    def dir(self, app_id: str) -> Path:
        # The id reaches us from the command line and becomes a path that
        # delete() removes, so never let it escape the store.
        if not _ID_RE.fullmatch(app_id):
            raise ConfigError(f"Invalid application id: {app_id!r}")
        return self.root / app_id

    def load(self, app_id: str) -> AppConfig:
        path = self.dir(app_id) / "config.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(AppConfig)}
            config = AppConfig(**{k: v for k, v in raw.items() if k in known})
        except FileNotFoundError:
            raise ConfigError(f"No such application: {app_id}") from None
        except (OSError, ValueError, TypeError, AttributeError) as error:
            raise ConfigError(f"Cannot read {path}: {error}") from None
        config.id = app_id
        return config

    def list(self) -> list[AppConfig]:
        configs = []
        if self.root.is_dir():
            for entry in self.root.iterdir():
                try:
                    configs.append(self.load(entry.name))
                except ConfigError:
                    continue  # one damaged entry must not hide the others
        return sorted(configs, key=lambda c: (c.name.casefold(), c.id))

    def save(self, config: AppConfig) -> None:
        config.validate()
        if not config.id:
            config.id = new_id(config.name)
        directory = self.dir(config.id)
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)  # environment variables may hold secrets
        write_atomic(directory / "config.json", json.dumps(asdict(config), indent=2) + "\n")

    def delete(self, app_id: str) -> None:
        shutil.rmtree(self.dir(app_id), ignore_errors=True)

    def load_state(self, app_id: str) -> dict:
        try:
            state = json.loads((self.dir(app_id) / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def save_state(self, app_id: str, state: dict) -> None:
        directory = self.dir(app_id)
        if directory.is_dir():  # it may have been deleted while running
            write_atomic(directory / "state.json", json.dumps(state))
