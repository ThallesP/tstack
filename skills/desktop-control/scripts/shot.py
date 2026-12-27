import shutil
import sys
import uuid

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

out = sys.argv[1]
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
loop = GLib.MainLoop()
result = {}


def on_response(conn, sender, path, iface, signal, params):
    code, results = params.unpack()
    result["code"] = code
    result["uri"] = results.get("uri")
    loop.quit()


token = "desk" + uuid.uuid4().hex[:12]
sender = bus.get_unique_name()[1:].replace(".", "_")
handle = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
bus.signal_subscribe(
    "org.freedesktop.portal.Desktop",
    "org.freedesktop.portal.Request",
    "Response",
    handle,
    None,
    Gio.DBusSignalFlags.NONE,
    on_response,
)
bus.call_sync(
    "org.freedesktop.portal.Desktop",
    "/org/freedesktop/portal/desktop",
    "org.freedesktop.portal.Screenshot",
    "Screenshot",
    GLib.Variant("(sa{sv})", ("", {"handle_token": GLib.Variant("s", token), "interactive": GLib.Variant("b", False)})),
    None,
    Gio.DBusCallFlags.NONE,
    8000,
    None,
)
GLib.timeout_add_seconds(10, loop.quit)
loop.run()
if result.get("code") != 0:
    print(f"screenshot failed: {result or 'no response'}", file=sys.stderr)
    sys.exit(1)
shutil.move(Gio.File.new_for_uri(result["uri"]).get_path(), out)
print(out)
