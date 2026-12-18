"""Private-bus FileManager1 fixture (executed with system PyGObject)."""

import json
import subprocess
import sys
from threading import Thread

from gi.repository import Gio, GLib

SERVICE = "org.freedesktop.FileManager1"
XML = """<node><interface name="org.freedesktop.FileManager1">
  <method name="ShowItems">
    <arg name="URIs" type="as" direction="in"/>
    <arg name="StartupId" type="s" direction="in"/>
  </method>
</interface></node>"""


def main():
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    loop = GLib.MainLoop()
    received = []
    client_result = []

    def on_call(connection, sender, path, interface, method, params, invocation):
        received.append(params.unpack())
        invocation.return_value(GLib.Variant("()", ()))

    def invoke_client():
        result = subprocess.run(
            [sys.argv[1], "-m", "fm_action_kit", "run-helper",
             "follow-symlink", "--", *sys.argv[2:]],
            capture_output=True, text=True, check=False,
        )
        client_result.append(result)
        GLib.idle_add(loop.quit)

    def acquired(*args):
        Thread(target=invoke_client, daemon=True).start()

    node = Gio.DBusNodeInfo.new_for_xml(XML)
    connection.register_object("/org/freedesktop/FileManager1", node.interfaces[0],
                               on_call, None, None)
    Gio.bus_own_name_on_connection(connection, SERVICE, Gio.BusNameOwnerFlags.NONE,
                                   acquired, None)
    GLib.timeout_add_seconds(25, loop.quit)
    loop.run()
    if not client_result or client_result[0].returncode != 0 or len(received) != 1:
        print(client_result, received, file=sys.stderr)
        return 1
    print(json.dumps(received[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
