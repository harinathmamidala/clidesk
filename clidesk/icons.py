"""Application icons: import the user's image, or find or draw a default one."""

from __future__ import annotations

import hashlib
import os
import shlex
from html import escape
from pathlib import Path

from .model import AppConfig, ConfigError, Store

SIZE = 256
IMAGE_SUFFIXES = (".png", ".svg", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico")
_COLORS = ("#3584e4", "#2190a4", "#3a944a", "#c88800", "#ed5b00", "#e62d42", "#d56199", "#9141ac")


def installed_icon(command: str) -> Path | None:
    """The icon that the tool's own package ships, if any."""
    try:
        name = os.path.basename(shlex.split(command)[0])
    except (ValueError, IndexError):
        return None
    if not name:
        return None
    for base in (Path.home() / ".local/share", Path("/usr/local/share"), Path("/usr/share")):
        hicolor = base / "icons/hicolor"
        for candidate in (
            hicolor / f"scalable/apps/{name}.svg",
            hicolor / f"512x512/apps/{name}.png",
            hicolor / f"256x256/apps/{name}.png",
            hicolor / f"128x128/apps/{name}.png",
            base / f"pixmaps/{name}.svg",
            base / f"pixmaps/{name}.png",
        ):
            if candidate.is_file():
                return candidate
    return None


def generated_svg(name: str) -> str:
    """A terminal tile with the initial of the application."""
    letter = next((c for c in name if c.isalnum()), ">").upper()
    color = _COLORS[hashlib.sha256(name.encode()).digest()[0] % len(_COLORS)]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect x="16" y="16" width="224" height="224" rx="48" fill="{color}"/>
  <text x="128" y="172" font-family="sans-serif" font-weight="bold" font-size="124" text-anchor="middle" fill="#fff">{escape(letter)}</text>
  <rect x="88" y="198" width="80" height="12" rx="6" fill="#fff" fill-opacity=".6"/>
</svg>
"""


def _to_png(source: Path) -> bytes:
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib

    try:
        image = GdkPixbuf.Pixbuf.new_from_file(str(source))
        scale = min(SIZE / image.get_width(), SIZE / image.get_height())
        width = max(1, round(image.get_width() * scale))
        height = max(1, round(image.get_height() * scale))
        image = image.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)
        canvas = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, SIZE, SIZE)
        canvas.fill(0)
        image.copy_area(0, 0, width, height, canvas, (SIZE - width) // 2, (SIZE - height) // 2)
        ok, data = canvas.save_to_bufferv("png", [], [])
    except GLib.Error as error:
        raise ConfigError(f"Cannot use {source.name} as an icon: {error.message}") from None
    if not ok:
        raise ConfigError(f"Cannot use {source.name} as an icon.")
    return data


def current_icon(store: Store, app_id: str) -> Path | None:
    return next(iter(sorted(store.dir(app_id).glob("icon-*"))), None)


def render_icon(config: AppConfig) -> tuple[bytes, str]:
    """Return the image data and file suffix for a configuration's icon."""
    source = Path(os.path.expanduser(config.icon)) if config.icon else None
    if source is None:
        source = installed_icon(config.command)
        if source is None:
            return generated_svg(config.name).encode(), ".svg"
    try:
        if source.suffix.lower() == ".svg":
            return source.read_bytes(), ".svg"
        source.open("rb").close()  # a clearer error than the image loader gives
    except OSError as error:
        raise ConfigError(f"Cannot read the icon {source}: {error.strerror}") from None
    return _to_png(source), ".png"


def install_icon(store: Store, config: AppConfig, rendered: tuple[bytes, str]) -> Path:
    """Write the icon into the app's directory and point the config at it.

    The name includes a content hash because desktop shells cache by path.
    """
    data, suffix = rendered
    directory = store.dir(config.id)
    target = directory / f"icon-{hashlib.sha256(data).hexdigest()[:12]}{suffix}"
    if not target.exists():
        tmp = directory / ".icon.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, target)
    for old in directory.glob("icon-*"):
        if old != target:
            old.unlink(missing_ok=True)
    if config.icon:
        config.icon = str(target)
    return target
