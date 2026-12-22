"""Talks to running applications over D-Bus.

Each generated app is a separate process owning its app id on the session bus,
so whether it runs, and asking it to quit, need no pid files.
"""

from __future__ import annotations

from gi.repository import Gio, GLib


def _call(name: str, path: str, interface: str, method: str, args: GLib.Variant,
          reply: str | None = None):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return bus.call_sync(name, path, interface, method, args,
                         GLib.VariantType(reply) if reply else None,
                         Gio.DBusCallFlags.NO_AUTO_START, 3000, None)


def is_running(app_id: str) -> bool:
    try:
        reply = _call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                      "NameHasOwner", GLib.Variant("(s)", (app_id,)), "(b)")
    except GLib.Error:
        return False
    return reply.unpack()[0]


def activate_action(app_id: str, action: str) -> bool:
    """Run an action of a running application; False if it did not take it."""
    try:
        _call(app_id, "/" + app_id.replace(".", "/"), "org.freedesktop.Application",
              "ActivateAction", GLib.Variant("(sava{sv})", (action, [], {})))
    except GLib.Error:
        return False
    return True
