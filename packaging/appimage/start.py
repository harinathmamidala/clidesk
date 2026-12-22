"""Entry point inside the AppImage.

Points GTK at the bundled files, makes it read them, then restores the original
environment so that nothing of the bundle reaches the launched tools.
"""
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [here, os.path.join(here, "packages")]

original = dict(os.environ)
with open(os.path.join(here, "loaders.cache.in"), encoding="utf-8") as template:
    cache = template.read().replace("@APPDIR@", here)
with tempfile.NamedTemporaryFile("w", suffix=".cache", encoding="utf-8") as loaders:
    loaders.write(cache)
    loaders.flush()
    os.environ.update({
        "GI_TYPELIB_PATH": f"{here}/typelibs",
        "GSETTINGS_SCHEMA_DIR": f"{here}/share/glib-2.0/schemas",
        "GDK_PIXBUF_MODULE_FILE": loaders.name,
        "GIO_MODULE_DIR": f"{here}/no-modules",
        "XDG_DATA_DIRS": f"{here}/share:"
                         + (original.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"),
    })
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, Gio, GLib

    import clidesk.builder  # noqa: F401  loads GTK, libadwaita and VTE

    GLib.get_system_data_dirs()
    Gio.SettingsSchemaSource.get_default()
    Gio.Vfs.get_default()
    GdkPixbuf.Pixbuf.get_formats()

launcher = original.get("APPIMAGE") or os.path.join(here, "AppRun")
for name in ("APPIMAGE", "APPDIR", "ARGV0", "OWD"):
    original.pop(name, None)
os.environ.clear()
os.environ.update(original)
os.environ["CLIDESK_LAUNCHER"] = launcher

from clidesk.cli import main  # noqa: E402

sys.exit(main())
