"""Build both GTK pages in an isolated display; never start the Windows client.

Run with xvfb-run -a dbus-run-session -- /usr/bin/python3 tools/gui_smoke.py.
"""
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gi.repository import GLib
import viewer_core as core
from viewer_app import Viewer


with mock.patch.object(core, "windows", return_value=[]), \
     mock.patch.object(core, "computers", return_value=[]), \
     mock.patch.object(core, "client_pids", return_value=[]), \
     mock.patch.object(core, "run", return_value=None):
    app = Viewer()
    app.register(None)
    app.activate()
    assert app.window.get_title() == "Jump Viewer"
    assert app.open_button.get_label() == "Open computer list"
    report = core.health()
    app.health_done(report, None)
    app.stack.set_visible_child_name("health")
    assert app.stack.get_visible_child_name() == "health"
    assert app.health_list.get_first_child() is not None
    context = GLib.MainContext.default()
    for _ in range(25):
        if not context.pending():
            break
        context.iteration(False)
    app.window.destroy()
    app.quit()
print("GTK home and health pages built successfully; no remote connection attempted")
